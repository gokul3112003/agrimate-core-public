"""ONNX Runtime CPU runner with model hashing. Needs the `onnx` extra."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


def sha256_file(path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


@dataclass
class ModelCard:
    """Sidecar `<model>.json`. Every shipped model needs one (ADR-0005)."""
    name: str
    labels: List[str]
    input_size: int
    licence: str
    source: str
    precision: str = "fp32"
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def load(cls, path) -> "ModelCard":
        d = json.loads(Path(path).read_text())
        known = {k: d.pop(k) for k in ("name", "labels", "input_size", "licence", "source", "precision") if k in d}
        return cls(**known, extra=d)


class OnnxRunner:
    def __init__(self, model_path, threads: Optional[int] = None, providers=("CPUExecutionProvider",)):
        try:
            import onnxruntime as ort
        except ImportError as exc:  # pragma: no cover - exercised only without the extra
            raise RuntimeError("onnxruntime is not installed; pip install 'chakra-edge-core[onnx]'") from exc
        self.model_path = Path(model_path)
        self.sha256 = sha256_file(self.model_path)
        opts = ort.SessionOptions()
        if threads:
            opts.intra_op_num_threads = int(threads)
            opts.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(self.model_path), sess_options=opts, providers=list(providers))
        self.inputs = [(i.name, i.shape, i.type) for i in self.session.get_inputs()]
        self.outputs = [o.name for o in self.session.get_outputs()]
        self.ort_version = ort.__version__

    def run(self, feed: Dict[str, Any]) -> Dict[str, Any]:
        return dict(zip(self.outputs, self.session.run(self.outputs, feed)))
