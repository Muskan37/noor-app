"""Tiny stand-in sentence encoder (character n-gram hashing).

NOT a real language model. It only lets tests and dry-runs exercise the
semantic-safety plumbing without downloading LaBSE. Similar spelling ->
similar vector; it does not understand meaning.
"""
import hashlib
import unicodedata


def stub_encoder(dim: int = 512):
    import numpy as np

    def encode(texts):
        out = np.zeros((len(texts), dim), dtype="float32")
        for r, t in enumerate(texts):
            t = " " + unicodedata.normalize("NFC", t.lower()) + " "
            for n in (2, 3, 4):
                for i in range(len(t) - n + 1):
                    h = int(hashlib.md5(t[i:i + n].encode()).hexdigest()[:8], 16)
                    out[r, h % dim] += 1.0
            norm = np.linalg.norm(out[r])
            if norm:
                out[r] /= norm
        return out
    return encode
