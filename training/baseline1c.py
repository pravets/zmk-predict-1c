"""Unigram baseline for the 1C model evaluation."""
import collections
from pathlib import Path

import numpy as np

from symbols1c import ID_CHAR

d = np.load(Path(__file__).resolve().parents[1] / "artifacts" / "data" / "data.npz")
tgt = d["val"][:, 1:].ravel()
tgt = tgt[tgt > 0]
cnt = collections.Counter(tgt.tolist())
top3 = [c for c, _ in cnt.most_common(3)]
print("unigram top3:", [ID_CHAR[c] for c in top3],
      "baseline top1 %.2f%% top3 %.2f%%" % (100 * cnt[top3[0]] / len(tgt),
                                            100 * sum(cnt[c] for c in top3) / len(tgt)))
