"""Pyroboros demo -- run me with:  python3 pyroboros.py examples/demo.py"""

from greeter import greet


def fib(n):
    return n if n < 2 else fib(n - 1) + fib(n - 2)


class Snake:
    def __init__(self, name):
        self.name = name

    def __repr__(self):
        return f"Snake({self.name!r})"

    def eat(self, other):
        return f"{self.name} eats {other.name}... ouroboros style"


print(greet("Mohamad"))
print("fib:", [fib(i) for i in range(10)])
print(Snake("Pyroboros").eat(Snake("its own tail")))

squares = {n: n * n for n in range(6) if n % 2 == 0}
print("squares:", squares)

try:
    raise ValueError("demo error")
except ValueError as error:
    print("caught:", error)
