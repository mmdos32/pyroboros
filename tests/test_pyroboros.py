"""Pyroboros tests: every snippet must print exactly what CPython prints."""

import io
import os
import sys
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pyroboros


def run_pyroboros(source):
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        pyroboros.run_source(source, "<test>")
    return buffer.getvalue()


def run_cpython(source):
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        exec(compile(source, "<test>", "exec"), {"__name__": "__main__"})
    return buffer.getvalue()


SNIPPETS = [
    # arithmetic and precedence
    "print(1 + 2 * 3, (1 + 2) * 3, 2 ** 10, 7 // 2, 7 % 2, 7 / 2)",
    "print(-2 ** 2, (-2) ** 2, 2 ** -1, 1 << 8, 255 >> 4, 5 & 3, 5 | 3, 5 ^ 3)",
    "print(0xFF, 0o17, 0b1010, 1_000_000, 3.5e2, .5, 1j + 2j)",
    "print(1 < 2 < 3, 3 > 2 > 1, 1 == 1.0, 'a' != 'b', None is None)",
    "print(True and 'yes', False or 'no', not [], 0 or '' or 'fallback')",
    # strings
    "s = 'hello'\nprint(s.upper(), s[1:3], s[::-1], len(s), s * 2)",
    "print('a,b,c'.split(','), '-'.join(['x', 'y']), '  pad  '.strip())",
    "name = 'Mohamad'\nprint(f'hi {name}, {len(name)} letters, {3.14159:.2f}')",
    "print('tab\\there', \"quote\\\"here\", r'raw\\n')",
    "print('one' 'two', 'x' in 'xyz', 'q' not in 'xyz')",
    # collections
    "xs = [3, 1, 2]\nxs.append(4)\nxs.sort()\nprint(xs, xs[-1], xs[1:3])",
    "d = {'a': 1, 'b': 2}\nd['c'] = 3\nprint(sorted(d.keys()), d.get('z', 9))",
    "print({1, 2, 2, 3}, (1,), (), [], {}, set())",
    "a, b = 1, 2\na, b = b, a\nprint(a, b)",
    "first, *rest = [1, 2, 3, 4]\nprint(first, rest)",
    "xs = [1, 2]\nys = xs\nxs += [3]\nprint(ys)",
    "print([x * x for x in range(6) if x % 2 == 0])",
    "print({k: k * k for k in range(4)}, {x % 3 for x in range(10)})",
    "print([[i + j for j in range(3)] for i in range(3)])",
    "print(sum(x for x in range(101)))",
    # control flow
    "total = 0\nfor i in range(10):\n    if i == 5:\n        continue\n    if i == 8:\n        break\n    total += i\nprint(total)",
    "n = 0\nwhile n < 5:\n    n += 1\nelse:\n    print('done', n)",
    "for i in range(3):\n    pass\nelse:\n    print('no break')",
    "x = 7\nprint('big' if x > 5 else 'small')",
    "if 1 > 2:\n    print('a')\nelif 2 > 1:\n    print('b')\nelse:\n    print('c')",
    # functions
    "def fib(n):\n    return n if n < 2 else fib(n - 1) + fib(n - 2)\n"
    "print([fib(i) for i in range(10)])",
    "def greet(name, punct='!'):\n    return 'hi ' + name + punct\n"
    "print(greet('a'), greet('b', '?'), greet(name='c'))",
    "def f(*args, **kwargs):\n    return args, kwargs\nprint(f(1, 2, x=3))",
    "def f(a, *, b=2):\n    return a + b\nprint(f(1), f(1, b=5))",
    "def outer():\n    count = 0\n    def inc():\n        nonlocal count\n        count += 1\n        return count\n    return inc\nf = outer()\nprint(f(), f(), f())",
    "square = lambda x: x * x\nprint(square(9), sorted([3, 1, 2], key=lambda v: -v))",
    "def deco(fn):\n    def wrapper(*a, **k):\n        return fn(*a, **k) * 10\n    return wrapper\n"
    "@deco\ndef add(a, b):\n    return a + b\nprint(add(1, 2))",
    "counter = 0\ndef bump():\n    global counter\n    counter += 1\nbump()\nbump()\nprint(counter)",
    "print(list(map(lambda x: x + 1, [1, 2])), list(filter(lambda x: x > 1, [0, 1, 2])))",
    # classes
    "class Point:\n    def __init__(self, x, y):\n        self.x = x\n        self.y = y\n"
    "    def __repr__(self):\n        return f'Point({self.x}, {self.y})'\n"
    "    def __add__(self, other):\n        return Point(self.x + other.x, self.y + other.y)\n"
    "print(Point(1, 2) + Point(3, 4))",
    "class Animal:\n    def speak(self):\n        return '...'\n"
    "class Dog(Animal):\n    def speak(self):\n        return 'woof'\n"
    "print(Dog().speak(), isinstance(Dog(), Animal))",
    "class A:\n    def who(self):\n        return 'A'\n"
    "class B(A):\n    def who(self):\n        return 'B>' + super().who()\nprint(B().who())",
    "class Box:\n    def __init__(self, v):\n        self._v = v\n"
    "    @property\n    def v(self):\n        return self._v * 2\n"
    "    @v.setter\n    def v(self, value):\n        self._v = value\n"
    "b = Box(3)\nprint(b.v)\nb.v = 10\nprint(b.v)",
    "class Counter:\n    count = 0\n"
    "    @classmethod\n    def make(cls):\n        cls.count += 1\n        return cls.count\n"
    "    @staticmethod\n    def hello():\n        return 'hi'\n"
    "print(Counter.make(), Counter.make(), Counter.hello())",
    "class Bag:\n    def __init__(self, items):\n        self.items = items\n"
    "    def __len__(self):\n        return len(self.items)\n"
    "    def __contains__(self, x):\n        return x in self.items\n"
    "    def __iter__(self):\n        return iter(self.items)\n"
    "bag = Bag([1, 2, 3])\nprint(len(bag), 2 in bag, [x * 10 for x in bag])",
    "class Temp:\n    def __init__(self, c):\n        self.c = c\n"
    "    def __eq__(self, other):\n        return self.c == other.c\n"
    "    def __lt__(self, other):\n        return self.c < other.c\n"
    "    def __repr__(self):\n        return f'Temp({self.c})'\n"
    "print(sorted([Temp(30), Temp(10), Temp(20)]), Temp(5) == Temp(5))",
    # exceptions
    "try:\n    x = 1 / 0\nexcept ZeroDivisionError as e:\n    print('caught', type(e).__name__)\n"
    "finally:\n    print('fin')",
    "try:\n    raise ValueError('bad')\nexcept (TypeError, ValueError) as e:\n    print('got', e)",
    "class MyError(Exception):\n    pass\n"
    "try:\n    raise MyError('oops')\nexcept MyError as e:\n    print('mine', e)",
    "try:\n    d = {}\n    print(d['missing'])\nexcept KeyError:\n    print('key error')\nelse:\n    print('no error')",
    "def risky():\n    try:\n        return 'from try'\n    finally:\n        print('cleanup')\nprint(risky())",
    # with
    "class CM:\n    def __enter__(self):\n        print('enter')\n        return 42\n"
    "    def __exit__(self, *args):\n        print('exit')\n        return False\n"
    "with CM() as value:\n    print('inside', value)",
    "class Suppress:\n    def __enter__(self):\n        return self\n"
    "    def __exit__(self, *args):\n        return True\n"
    "with Suppress():\n    raise ValueError('hidden')\nprint('survived')",
    # imports of the standard library
    "import math\nprint(math.floor(3.7), math.gcd(12, 18))",
    "from math import sqrt, pi\nprint(sqrt(16), round(pi, 2))",
    "import json\nprint(json.dumps({'a': [1, 2]}, sort_keys=True))",
    # misc builtins
    "print(abs(-5), min(3, 1, 2), max([4, 9]), sum([1, 2, 3]), round(2.567, 2))",
    "print(list(enumerate('ab')), list(zip([1, 2], 'xy')))",
    "print(int('42'), float('1.5'), str(99), bool(0), chr(65), ord('A'))",
    "x = [1, 2, 3]\ndel x[0]\nprint(x)\ny = 5\ndel y\nprint('deleted')",
    "print('semi'); print('colon')",
    "value = 10\nvalue *= 3\nvalue -= 5\nvalue //= 2\nprint(value)",
    "a = b = [1]\na.append(2)\nprint(b)",
    "assert 1 + 1 == 2\nprint('assert ok')",
    "def annotated(x: int, y: int = 2) -> int:\n    return x + y\nprint(annotated(3))",
    "data = {'users': [{'name': 'a', 'tags': ['x', 'y']}]}\n"
    "print(data['users'][0]['tags'][1])",
    "print([1, 2, 3][::-1], 'abcdef'[::2], (1, 2, 3)[1:])",
    # generators (v0.2)
    "def counter(n):\n    i = 0\n    while i < n:\n        yield i\n        i += 1\n"
    "print(list(counter(4)), sum(counter(5)))",
    "def echo():\n    received = yield 'ready'\n    yield 'got ' + received\n"
    "gen = echo()\nprint(next(gen))\nprint(gen.send('hello'))",
    "def inner():\n    yield 1\n    yield 2\n    return 99\n"
    "def outer():\n    result = yield from inner()\n    yield result\n"
    "print(list(outer()))",
    "def naturals():\n    n = 0\n    while True:\n        yield n\n        n += 1\n"
    "gen = naturals()\nprint([next(gen) for _ in range(5)])",
    "log = []\ndef track(x):\n    log.append(x)\n    return x\n"
    "gen = (track(x) for x in range(3))\nprint('before', log)\n"
    "print(next(gen), log)\nprint(list(gen), log)",
    "def gen():\n    try:\n        yield 1\n        yield 2\n    finally:\n        print('cleanup')\n"
    "g = gen()\nprint(next(g))\ng.close()\nprint('closed')",
    "class Countdown:\n    def __init__(self, n):\n        self.n = n\n"
    "    def __iter__(self):\n        i = self.n\n        while i > 0:\n            yield i\n            i -= 1\n"
    "print(list(Countdown(3)))",
    "print(isinstance([], list), isinstance(1, int), isinstance('a', str),"
    " type([]) is list, type({}) is dict)",
    # audit fixes (v0.2.1)
    "def f(): print('a'); return 7\nprint(f())",
    "print(f'{42}', f'{42:05d}')",
    "try:\n    try:\n        raise ValueError('inner')\n"
    "    except ValueError as e:\n        raise RuntimeError('outer') from e\n"
    "except RuntimeError as e:\n    print(e, type(e.__cause__).__name__)",
    "print(isinstance(True, int), isinstance(True, bool))",
    # walrus (v0.3)
    "data = [1, 2, 3, 4]\nif (n := len(data)) > 2:\n    print('len', n)\n"
    "total = 0\nwhile (x := total + 1) < 4:\n    total = x\nprint(total, x)",
    "print([y for v in [1, 2, 3, 4] if (y := v * 2) > 4], y)",
    "print(f'{(z := 9)} {z}', {(b := 2): b * 10})",
    # match (v0.3)
    "for value in [1, 2, 9]:\n    match value:\n"
    "        case 1 | 2:\n            print('small', value)\n"
    "        case _:\n            print('big', value)",
    "match [1, 2, 3, 4]:\n    case [first, *middle, last]:\n"
    "        print(first, middle, last)",
    "match {'a': 1, 'b': 2, 'c': 3}:\n"
    "    case {'a': a, **rest}:\n        print(a, rest)",
    "class Point:\n    __match_args__ = ('x', 'y')\n"
    "    def __init__(self, x, y):\n        self.x = x\n        self.y = y\n"
    "match Point(0, 5):\n    case Point(0, y):\n        print('on y', y)\n"
    "    case Point(x=x, y=y):\n        print(x, y)",
    "def describe(value):\n    match value:\n"
    "        case int() as n if n > 10:\n            return 'big int'\n"
    "        case str() as s:\n            return 'str ' + s\n"
    "        case None:\n            return 'none'\n"
    "        case _:\n            return 'other'\n"
    "print(describe(42), describe('hi'), describe(None), describe(3.5))",
    "class Color:\n    RED = 1\n    BLUE = 2\n"
    "match 2:\n    case Color.RED:\n        print('red')\n"
    "    case Color.BLUE:\n        print('blue')\n"
    "match -3:\n    case -3:\n        print('minus three')\n"
    "    case _:\n        print('other')",
    "match [[1, 2], [3]]:\n    case [[a, b], [c]]:\n        print(a, b, c)\n"
    "match (1, 2):\n    case 1, 2:\n        print('bare pair')",
    "match = 5\ncase = 6\nprint(match, case)",
    "match 99:\n    case 1:\n        print('one')\nprint('no case ok')\n"
    "match 5:\n    case (only,):\n        print('bad')\n"
    "    case other:\n        print('capture', other)",
    # async / await (v0.4)
    "import asyncio\n"
    "async def add(a, b):\n    await asyncio.sleep(0)\n    return a + b\n"
    "async def main():\n    print(await add(2, 3))\n"
    "    print(await asyncio.gather(add(1, 1), add(2, 2)))\n"
    "    task = asyncio.create_task(add(10, 20))\n    print(await task)\n"
    "    return 42\nprint(asyncio.run(main()))",
    "import asyncio\n"
    "async def worker(name, log):\n    for i in range(3):\n"
    "        log.append((name, i))\n        await asyncio.sleep(0)\n"
    "async def main():\n    log = []\n"
    "    await asyncio.gather(worker('a', log), worker('b', log))\n"
    "    print(log)\nasyncio.run(main())",
    "import asyncio\n"
    "async def agen(n):\n    for i in range(n):\n"
    "        await asyncio.sleep(0)\n        yield i * i\n"
    "class Session:\n"
    "    async def __aenter__(self):\n        print('enter')\n"
    "        return self\n"
    "    async def __aexit__(self, *args):\n        print('exit')\n"
    "        return False\n"
    "async def main():\n    async with Session():\n        print('inside')\n"
    "    total = 0\n    async for value in agen(4):\n"
    "        total += value\n    print('agen', total)\nasyncio.run(main())",
    "import asyncio\n"
    "async def double(x):\n    await asyncio.sleep(0)\n    return x * 2\n"
    "async def agen(n):\n    for i in range(n):\n        yield i\n"
    "async def main():\n"
    "    print([x async for x in agen(3)])\n"
    "    print([await double(x) for x in range(3)])\n"
    "    print([x async for x in (await double(i) async for i in agen(3))])\n"
    "asyncio.run(main())",
    "import asyncio\n"
    "class Counter:\n"
    "    def __init__(self, n):\n        self.n = n\n        self.i = 0\n"
    "    def __aiter__(self):\n        return self\n"
    "    async def __anext__(self):\n"
    "        if self.i >= self.n:\n            raise StopAsyncIteration\n"
    "        self.i += 1\n        return self.i\n"
    "class Later:\n"
    "    def __await__(self):\n"
    "        yield from asyncio.sleep(0).__await__()\n"
    "        return 'later'\n"
    "async def main():\n    seen = []\n"
    "    async for value in Counter(3):\n        seen.append(value)\n"
    "    print(seen, await Later())\nasyncio.run(main())",
    "import asyncio\n"
    "async def cancellable():\n    try:\n"
    "        await asyncio.sleep(10)\n"
    "    except asyncio.CancelledError:\n"
    "        print('worker cancelled')\n        raise\n"
    "    finally:\n        print('worker cleanup')\n"
    "async def main():\n"
    "    task = asyncio.create_task(cancellable())\n"
    "    await asyncio.sleep(0)\n    task.cancel()\n"
    "    try:\n        await task\n"
    "    except asyncio.CancelledError:\n"
    "        print('main saw cancel')\nasyncio.run(main())",
    "import asyncio\n"
    "class MyError(Exception):\n    pass\n"
    "async def boom():\n    await asyncio.sleep(0)\n"
    "    raise MyError('kaboom')\n"
    "async def main():\n    try:\n        await boom()\n"
    "    except MyError as e:\n        print('caught', e)\n"
    "asyncio.run(main())\n"
    "try:\n    asyncio.run(boom())\nexcept MyError as e:\n"
    "    print('outer caught', e)",
    "import asyncio\n"
    "def deco(fn):\n"
    "    async def wrapper(*args, **kwargs):\n"
    "        print('before')\n"
    "        result = await fn(*args, **kwargs)\n"
    "        print('after')\n        return result\n"
    "    return wrapper\n"
    "@deco\nasync def greet(name):\n    return 'hi ' + name\n"
    "class Service:\n"
    "    async def fetch(self, x):\n"
    "        await asyncio.sleep(0)\n        return x + 1\n"
    "async def main():\n    print(await greet('mohamad'))\n"
    "    print(await Service().fetch(41))\nasyncio.run(main())",
    "class Park:\n"
    "    def __await__(self):\n"
    "        result = yield 'parked'\n        return result\n"
    "async def parker():\n    try:\n"
    "        return await Park()\n"
    "    except ValueError:\n        return 'recovered'\n"
    "coro = parker()\nprint('yielded', coro.send(None))\n"
    "try:\n    coro.throw(ValueError)\n"
    "except StopIteration as e:\n    print('throw result', e.value)\n"
    "coro = parker()\nprint('yielded', coro.send(None))\n"
    "try:\n    coro.send('sent-value')\n"
    "except StopIteration as e:\n    print('send result', e.value)",
    "import asyncio\n"
    "async def main():\n    lock = asyncio.Lock()\n"
    "    async with lock:\n        print('locked', lock.locked())\n"
    "    print('unlocked', lock.locked())\n"
    "    queue = asyncio.Queue()\n"
    "    await queue.put(1)\n    await queue.put(2)\n"
    "    print(await queue.get(), await queue.get())\n"
    "    try:\n"
    "        await asyncio.wait_for(asyncio.sleep(10), timeout=0.01)\n"
    "    except TimeoutError:\n        print('timed out')\n"
    "asyncio.run(main())",
    "import asyncio\n"
    "async def agen():\n    try:\n        yield 1\n        yield 2\n"
    "    finally:\n        print('agen cleanup')\n"
    "async def main():\n    gen = agen()\n"
    "    print(await gen.__anext__())\n    await gen.aclose()\n"
    "asyncio.run(main())",
    "try:\n    raise ValueError\nexcept ValueError:\n"
    "    print('raised class')",
]


class DifferentialTests(unittest.TestCase):
    def test_snippets_match_cpython(self):
        for index, source in enumerate(SNIPPETS):
            with self.subTest(snippet=index):
                self.assertEqual(run_pyroboros(source), run_cpython(source),
                                 "snippet %d:\n%s" % (index, source))


class ErrorTests(unittest.TestCase):
    def test_name_error(self):
        with self.assertRaises(pyroboros.PyroborosError):
            pyroboros.run_source("print(undefined_name)")

    def test_syntax_error(self):
        with self.assertRaises(pyroboros.PyroborosError):
            pyroboros.run_source("def broken(:\n    pass")

    def test_uncaught_exception(self):
        with self.assertRaises(pyroboros._Raise):
            pyroboros.run_source("raise ValueError('boom')")

    def test_traceback_through_calls(self):
        source = ("def inner():\n"
                  "    raise ValueError('boom')\n"
                  "def outer():\n"
                  "    inner()\n"
                  "outer()\n")
        with self.assertRaises(pyroboros._Raise) as caught:
            pyroboros.run_source(source, "prog.py")
        text = pyroboros.format_error(caught.exception,
                                      pyroboros.Interpreter())
        self.assertIn("Traceback (most recent call last):", text)
        module_at = text.index('File "prog.py", line 5, in <module>')
        outer_at = text.index('File "prog.py", line 4, in outer')
        inner_at = text.index('File "prog.py", line 2, in inner')
        self.assertLess(module_at, outer_at)
        self.assertLess(outer_at, inner_at)
        self.assertTrue(text.endswith("ValueError: boom"))

    def test_traceback_name_error(self):
        with self.assertRaises(pyroboros.PyroborosError) as caught:
            pyroboros.run_source("x = 1\nprint(undefined_name)\n",
                                 "prog.py")
        text = pyroboros.format_error(caught.exception,
                                      pyroboros.Interpreter())
        self.assertIn('File "prog.py", line 2, in <module>', text)
        self.assertIn("NameError", text)

    def test_traceback_through_generator(self):
        source = ("def gen():\n"
                  "    yield 1\n"
                  "    raise RuntimeError('gen boom')\n"
                  "for value in gen():\n"
                  "    print(value)\n")
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            with self.assertRaises(pyroboros._Raise) as caught:
                pyroboros.run_source(source, "prog.py")
        self.assertEqual(buffer.getvalue(), "1\n")
        text = pyroboros.format_error(caught.exception,
                                      pyroboros.Interpreter())
        self.assertIn('File "prog.py", line 4, in <module>', text)
        self.assertIn('File "prog.py", line 3, in gen', text)
        self.assertTrue(text.endswith("RuntimeError: gen boom"))

    def test_await_outside_async(self):
        with self.assertRaises(pyroboros.PyroborosError):
            pyroboros.run_source("x = await thing\n")
        with self.assertRaises(pyroboros.PyroborosError):
            pyroboros.run_source(
                "async def f():\n    return 1\n"
                "def g():\n    return await f()\n"
                "import asyncio\nasyncio.run(g())\n")

    def test_traceback_through_async(self):
        source = ("import asyncio\n"
                  "async def boom():\n"
                  "    raise ValueError('kaboom')\n"
                  "async def main():\n"
                  "    await boom()\n"
                  "asyncio.run(main())\n")
        with self.assertRaises(pyroboros._Raise) as caught:
            pyroboros.run_source(source, "prog.py")
        text = pyroboros.format_error(caught.exception,
                                      pyroboros.Interpreter())
        module_at = text.index('File "prog.py", line 6, in <module>')
        main_at = text.index('File "prog.py", line 5, in main')
        boom_at = text.index('File "prog.py", line 3, in boom')
        self.assertLess(module_at, main_at)
        self.assertLess(main_at, boom_at)
        self.assertTrue(text.endswith("ValueError: kaboom"))

    def test_no_cheating(self):
        # The interpreter itself must not lean on CPython's parser/evaluator.
        path = os.path.join(os.path.dirname(__file__), "..", "pyroboros.py")
        with open(path, encoding="utf-8") as handle:
            source = handle.read()
        for forbidden in ("import ast", "import tokenize", "eval(",
                          "exec(", "compile("):
            self.assertNotIn(forbidden, source)


class SelfHostingTests(unittest.TestCase):
    def test_pyroboros_runs_pyroboros(self):
        # The headline feature: the interpreter interpreting itself.
        import subprocess
        root = os.path.join(os.path.dirname(__file__), "..")
        result = subprocess.run(
            [sys.executable, "pyroboros.py", "pyroboros.py", "-c",
             "def fib(n):\n"
             "    return n if n < 2 else fib(n - 1) + fib(n - 2)\n"
             "print([fib(i) for i in range(6)])"],
            cwd=root, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "[0, 1, 1, 2, 3, 5]")


if __name__ == "__main__":
    unittest.main()
