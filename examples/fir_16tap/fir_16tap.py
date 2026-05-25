TAPS = [3, -2, 5, 7, -1, 4, 0, 6, -3, 2, 1, -4, 8, -5, 2, 3]


def fir_16tap(samples: list[int]) -> int:
    if len(samples) != 16:
        raise ValueError("fir_16tap expects exactly 16 samples")
    return sum(coeff * sample for coeff, sample in zip(TAPS, samples, strict=True))


if __name__ == "__main__":
    import sys

    values = [int(value) for value in sys.argv[1:]]
    print(fir_16tap(values))
