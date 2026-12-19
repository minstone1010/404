"""Measure masking throughput on synthetic Korean text without touching the app DB."""

import argparse
import time

import torch

from . import masking


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=500)
    parser.add_argument("--batches", nargs="+", type=int, default=[16, 32, 64])
    args = parser.parse_args()
    if args.count < 1 or any(not 1 <= n <= 256 for n in args.batches):
        parser.error("count >= 1, batch = 1..256")
    if not masking.masking_device().startswith("cuda") or not torch.cuda.is_available():
        parser.error("CUDA GPU가 필요합니다.")
    device = torch.device(masking.masking_device())
    records = [
        dict(
            title=f"열차 이용 안내 요청 {i}",
            question=f"문의 {i}번입니다. 홍길동입니다. "
            + "서울역 열차 승강장으로 가는 길과 엘리베이터 위치를 알려주세요. "
            * (1 + i % 12)
            + "연락처 010-0000-0000",
            receivedAt="2026-01-01",
        )
        for i in range(args.count)
    ]
    width = masking.reference_batch_size()
    masking.mask_reference_records(records[:width])
    engine = masking._engine
    baseline = None
    fastest = (0, 0)
    for size in args.batches:
        for model in (engine.base, engine.expert):
            if model is not None:
                model.batch_size = size
        torch.cuda.synchronize(device)
        torch.cuda.reset_peak_memory_stats(device)
        start = time.monotonic()
        output = []
        for i in range(0, len(records), width):
            output.extend(masking.mask_reference_records(records[i : i + width]))
        torch.cuda.synchronize(device)
        rate = len(records) / (time.monotonic() - start)
        peak = torch.cuda.max_memory_allocated(device) / 2**30
        if baseline is None:
            baseline = output
        different = sum(a != b for a, b in zip(output, baseline, strict=True))
        print(
            f"batch={size} effective={engine.base.batch_size} {rate:.2f}건/초 "
            f"peak={peak:.2f}GiB 기준 대비 차이={different}건"
        )
        if not different and rate > fastest[0]:
            fastest = (rate, engine.base.batch_size)
    print(f"동일 출력 중 최고 속도 설정 VOC_GPU_BATCH={fastest[1]}")


if __name__ == "__main__":
    main()
