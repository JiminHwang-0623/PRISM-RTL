def matrix_vector_4x4(matrix: list[list[int]], vector: list[int]) -> list[int]:
    if len(matrix) != 4 or any(len(row) != 4 for row in matrix) or len(vector) != 4:
        raise ValueError("expected a 4x4 matrix and 4-element vector")
    return [sum(row[i] * vector[i] for i in range(4)) for row in matrix]
