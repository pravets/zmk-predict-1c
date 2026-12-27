"""Causal character transformer for the 1C BSL alphabet, MKS1 packed format.

Architecture: 5 layers, width 24, 4 heads, hidden 64, context 64, 100 symbols.
The packed file stores one float scale and signed 8-bit weights per table.
"""

from __future__ import annotations

import math
import struct
from pathlib import Path

import torch
from torch import nn
from torch.nn import functional as F

from symbols1c import SYMBOLS

WIDTH, LAYERS, HEADS, HIDDEN, CONTEXT = 24, 5, 4, 64, 64
HEAD_SIZE = WIDTH // HEADS
THETA = 100.0
HEADER = struct.pack("<4s6B2xf", b"MKS1", SYMBOLS, WIDTH, LAYERS, HEADS, HIDDEN, CONTEXT, THETA)


def packed_size(symbols: int = SYMBOLS) -> int:
    weights = symbols * WIDTH + 24 + LAYERS * (
        WIDTH + 3 * WIDTH * WIDTH + WIDTH * WIDTH + WIDTH + 2 * HIDDEN * WIDTH + HIDDEN * WIDTH
    )
    scales = 2 + LAYERS * 9
    return 16 + weights + 4 * scales


PACKED_SIZE = packed_size()
assert packed_size(43) == 36060, packed_size(43)


def _rms(x: torch.Tensor, gain: torch.Tensor) -> torch.Tensor:
    return x * torch.rsqrt(x.square().mean(dim=-1, keepdim=True) + 1e-6) * gain


def _quantized_kv(x: torch.Tensor) -> torch.Tensor:
    scale = x.abs().amax(dim=(-2, -1), keepdim=True).clamp_min(1e-12) / 32767.0
    v = x / scale
    return (v.abs() + 0.5).floor() * v.sign() * scale


def _rope(x: torch.Tensor, cos: torch.Tensor, sin: torch.Tensor) -> torch.Tensor:
    first, second = x.chunk(2, dim=-1)
    return torch.cat((first * cos - second * sin, second * cos + first * sin), dim=-1)


class Block(nn.Module):
    def __init__(self):
        super().__init__()
        self.attention_norm = nn.Parameter(torch.ones(WIDTH))
        self.qkv = nn.Linear(WIDTH, WIDTH * 3, bias=False)
        self.out = nn.Linear(WIDTH, WIDTH, bias=False)
        self.mlp_norm = nn.Parameter(torch.ones(WIDTH))
        self.gate_up = nn.Linear(WIDTH, HIDDEN * 2, bias=False)
        self.down = nn.Linear(HIDDEN, WIDTH, bias=False)
        nn.init.normal_(self.out.weight, std=0.02)
        nn.init.normal_(self.down.weight, std=0.02)

    def forward(self, x: torch.Tensor, cos: torch.Tensor, sin: torch.Tensor,
                emulate_kv: bool = False) -> torch.Tensor:
        batch, time, _ = x.shape
        projected = self.qkv(_rms(x, self.attention_norm)).view(
            batch, time, 3, HEADS, HEAD_SIZE
        )
        q = _rope(projected[:, :, 0], cos, sin)
        k = _rope(projected[:, :, 1], cos, sin)
        v = projected[:, :, 2]
        if emulate_kv:
            k = _quantized_kv(k)
            v = _quantized_kv(v)
        attended = F.scaled_dot_product_attention(
            q.transpose(1, 2), k.transpose(1, 2), v.transpose(1, 2), is_causal=True
        )
        x = x + self.out(attended.transpose(1, 2).reshape(batch, time, WIDTH))
        gate, up = self.gate_up(_rms(x, self.mlp_norm)).chunk(2, dim=-1)
        return x + self.down(F.silu(gate) * up)


class Model(nn.Module):
    """Map [batch, time] symbol IDs to [batch, time, SYMBOLS] next-symbol logits."""

    def __init__(self):
        super().__init__()
        self.symbols = nn.Embedding(SYMBOLS, WIDTH)
        nn.init.normal_(self.symbols.weight, std=0.12)
        self.stack = nn.ModuleList(Block() for _ in range(LAYERS))
        self.final_norm = nn.Parameter(torch.ones(WIDTH))
        rates = THETA ** (
            -torch.arange(0, HEAD_SIZE, 2, dtype=torch.float32) / HEAD_SIZE
        )
        positions = torch.arange(CONTEXT, dtype=torch.float32)
        angles = torch.outer(positions, rates)
        self.register_buffer("cos", angles.cos().view(CONTEXT, 1, 1, -1), persistent=False)
        self.register_buffer("sin", angles.sin().view(CONTEXT, 1, 1, -1), persistent=False)

    def forward(self, ids: torch.Tensor, *, emulate_kv: bool = False) -> torch.Tensor:
        if ids.ndim != 2 or not 1 <= ids.shape[1] <= CONTEXT:
            raise ValueError(f"Expected [batch, time] with 1 <= time <= {CONTEXT}")
        time = ids.shape[1]
        cos = self.cos[:time].reshape(1, time, 1, HEAD_SIZE // 2)
        sin = self.sin[:time].reshape(1, time, 1, HEAD_SIZE // 2)
        hidden = self.symbols(ids)
        for block in self.stack:
            hidden = block(hidden, cos, sin, emulate_kv)
        return F.linear(_rms(hidden, self.final_norm), self.symbols.weight)

    def _weight_tables(self):
        yield self.symbols.weight
        for block in self.stack:
            yield block.attention_norm
            yield from block.qkv.weight.chunk(3)
            yield block.out.weight
            yield block.mlp_norm
            yield from block.gate_up.weight.chunk(2)
            yield block.down.weight
        yield self.final_norm

    @torch.no_grad()
    def export(self, path):
        payload = bytearray(HEADER)
        for table in self._weight_tables():
            flat = table.detach().cpu().float().reshape(-1)
            if not torch.isfinite(flat).all():
                raise ValueError("Non-finite model weights")
            scale = flat.abs().amax().clamp_min(1e-12) / 127.0
            quantized = (flat / scale).round().clamp(-127, 127).to(torch.int8)
            payload.extend(struct.pack("<f", scale.item()))
            payload.extend(quantized.view(torch.uint8).tolist())
        if len(payload) != PACKED_SIZE:
            raise RuntimeError(f"Unexpected MKS1 size {len(payload)} != {PACKED_SIZE}")
        Path(path).write_bytes(payload)

    @torch.no_grad()
    def load_packed(self, path):
        blob = bytearray(Path(path).read_bytes())
        if len(blob) != PACKED_SIZE or not blob.startswith(HEADER):
            raise ValueError("Incompatible MKS1 header or payload size")
        cursor = len(HEADER)
        for table in self._weight_tables():
            scale, = struct.unpack_from("<f", blob, cursor)
            cursor += 4
            if not math.isfinite(scale) or scale <= 0:
                raise ValueError(f"Invalid MKS1 table scale at {cursor}")
            raw = torch.frombuffer(blob, dtype=torch.int8, count=table.numel(), offset=cursor)
            table.copy_(raw.view_as(table).float() * scale)
            cursor += table.numel()
        if cursor != len(blob):
            raise ValueError("Unexpected MKS1 trailing data")
        return self
