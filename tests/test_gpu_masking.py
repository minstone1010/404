from types import SimpleNamespace

import pytest
import torch

from backend import masking
from masking.engine import Masker


def test_windows_obey_length_budget_and_restore_all_indices():
    model = Masker(rules_only=True, batch_size=64)
    lengths = [384, 17, 8, 9, 5, 127, 131, 300] * 37
    groups = list(model._batch_windows(lengths))
    assert sorted(i for group in groups for i in group) == list(range(len(lengths)))
    for group in groups:
        assert len(group) <= 64
        assert len(group) * ((max(lengths[i] for i in group) + 7) // 8 * 8) <= 8192


def test_cuda_retry_no_skips(monkeypatch):
    model = Masker(rules_only=True, batch_size=8)
    model.device = torch.device("cuda")
    model.torch = torch
    calls = []

    def forward(encoded, indices, detectors):
        calls.append(list(indices))
        if len(indices) > 2:
            raise torch.cuda.OutOfMemoryError()
        return indices

    monkeypatch.setattr(model, "_forward", forward)
    monkeypatch.setattr(torch.cuda, "empty_cache", lambda: None)
    result = list(model._infer_windows(None, list(range(8)), [model]))
    assert [x for _, block in result for x in block] == list(range(8))
    assert calls[0] == list(range(8))
    assert model.batch_size == 2

    def fail(*args):
        raise torch.cuda.OutOfMemoryError()

    monkeypatch.setattr(model, "_forward", fail)
    with pytest.raises(torch.cuda.OutOfMemoryError):
        list(model._infer_windows(None, [0], [model]))


def test_shared_inference_keeps_bio_votes_separate():
    class Tokens:
        model_input_names = ["input_ids"]

        def __call__(self, *args, **kwargs):
            return dict(
                input_ids=[[0, 1, 2], [0, 2, 3], [0, 4, 5]],
                offset_mapping=[
                    [(0, 0), (0, 1), (1, 2)],
                    [(0, 0), (1, 2), (2, 3)],
                    [(0, 0), (0, 1), (1, 2)],
                ],
                overflow_to_sample_mapping=[0, 0, 1],
            )

        def pad(self, features, **kwargs):
            return SimpleNamespaceToDevice(
                input_ids=torch.tensor([f["input_ids"] for f in features])
            )

    class SimpleNamespaceToDevice(dict):
        def to(self, device):
            return self

    class Classifier:
        def __init__(self, label):
            self.config = SimpleNamespace(
                id2label={0: "O", 1: "B-" + label, 2: "I-" + label}
            )

        def __call__(self, input_ids):
            ids = torch.tensor([0, 1, 2, 2, 0, 0])[input_ids]
            return SimpleNamespace(
                logits=torch.nn.functional.one_hot(ids, 3).float() * 8
            )

    models = [Masker(rules_only=True) for _ in range(2)]
    for model, label in zip(models, ["name", "phone"]):
        model.torch, model.device = torch, torch.device("cpu")
        model.model, model.tokenizer, model.max_length = (
            Classifier(label),
            Tokens(),
            384,
        )
    result = models[0].predict_many(["가나다", "라바"], models)
    for docs, label in zip(result, ["name", "phone"]):
        assert [(s.start, s.end, s.type) for s in docs[0]] == [(0, 3, label)]
        assert docs[1] == []


def test_gpu_records_override(monkeypatch):
    monkeypatch.setenv("VOC_MASKING_MODE", "local")
    monkeypatch.setenv("VOC_MASKING_DEVICE", "cuda:0")
    monkeypatch.setenv("VOC_GPU_RECORDS", "96")
    assert masking.reference_batch_size() == 96
    monkeypatch.setenv("VOC_GPU_RECORDS", "0")
    with pytest.raises(ValueError):
        masking.reference_batch_size()
    monkeypatch.setenv("VOC_MASKING_DEVICE", "cpu")
    assert masking.reference_batch_size() == 16
