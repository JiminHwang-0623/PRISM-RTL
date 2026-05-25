def gcd(a: int, b: int) -> int:
    while b:
        a, b = b, a % b
    return abs(a)


if __name__ == "__main__":
    import sys

    lhs = int(sys.argv[1])
    rhs = int(sys.argv[2])
    print(gcd(lhs, rhs))
