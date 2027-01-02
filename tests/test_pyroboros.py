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
    # Register a real __main__ module for the snippet, like a
    # script run: pickle's global lookup finds the snippet's
    # classes and functions there.
    import types
    module = types.ModuleType("__main__")
    old_main = sys.modules.get("__main__")
    sys.modules["__main__"] = module
    try:
        with redirect_stdout(buffer):
            exec(compile(source, "<test>", "exec"), module.__dict__)
    finally:
        sys.modules["__main__"] = old_main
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
    # descriptors / metaclasses / slots / scoping (v0.5)
    """
class Desc:
    def __set_name__(self, owner, name):
        print('set_name', owner.__name__, name)
        self.name = name
    def __get__(self, obj, objtype=None):
        if obj is None:
            return 'class access'
        return obj.__dict__.get(self.name, 'unset')
    def __set__(self, obj, value):
        obj.__dict__[self.name] = value * 2
    def __delete__(self, obj):
        del obj.__dict__[self.name]
class C:
    x = Desc()
c = C()
print(C.x, c.x)
c.x = 21
print(c.x, c.__dict__)
del c.x
print(c.x)
""",
    """
class NonData:
    def __get__(self, obj, objtype=None):
        return 'descriptor'
class Data:
    def __get__(self, obj, objtype=None):
        return 'data descriptor'
    def __set__(self, obj, value):
        obj.__dict__['stored'] = value
class C:
    a = NonData()
    b = Data()
c = C()
c.__dict__['a'] = 'instance'
c.__dict__['b'] = 'instance'
print(c.a, c.b)
c.b = 5
print(c.__dict__)
""",
    """
class Missing:
    def __get__(self, obj, objtype=None):
        raise AttributeError('nope')
class C:
    x = Missing()
    def __getattr__(self, name):
        return 'fallback ' + name
c = C()
print(c.x, c.other)
""",
    """
class Meta(type):
    def __new__(mcls, name, bases, ns):
        print('meta new', name)
        ns['added'] = 99
        return super().__new__(mcls, name, bases, ns)
    def __init__(cls, name, bases, ns):
        print('meta init', name)
    def __call__(cls, *args, **kwargs):
        print('meta call', cls.__name__)
        return super().__call__(*args, **kwargs)
    def greet(cls):
        return 'hello from ' + cls.__name__
class C(metaclass=Meta):
    x = 1
print(type(C).__name__, isinstance(C, Meta), issubclass(Meta, type))
print(C.added, C.greet())
c = C()
print(type(c).__name__, c.x)
""",
    """
class Parent:
    def __init_subclass__(cls, **kwargs):
        print('subclass', cls.__name__, kwargs)
class Child(Parent, tag=3):
    pass
class GrandChild(Child):
    pass
""",
    """
Dynamic = type('Dynamic', (), {'x': 7, 'get': lambda self: self.x})
d = Dynamic()
print(d.get(), type(d).__name__, Dynamic.__name__)
""",
    """
class Point:
    __slots__ = ('x', 'y')
    def __init__(self, x, y):
        self.x = x
        self.y = y
p = Point(1, 2)
print(p.x, p.y, type(Point.x).__name__)
try:
    p.z = 3
except AttributeError as e:
    print('slots', e)
try:
    print(p.__dict__)
except AttributeError as e:
    print('no dict', e)
class Point3(Point):
    pass
p3 = Point3(1, 2)
p3.z = 3
print(p3.x, p3.z, p3.__dict__)
""",
    """
class S:
    __slots__ = ('a', 'b')
s = S()
s.a = 1
try:
    print(s.b)
except AttributeError as e:
    print('unset', e)
del s.a
try:
    print(s.a)
except AttributeError as e:
    print('deleted', e)
try:
    class Bad:
        __slots__ = ('a',)
        a = 1
except ValueError as e:
    print('conflict', e)
""",
    """
x = 10
def f():
    print(x)
    x = 1
try:
    f()
except UnboundLocalError as e:
    print('unbound', e)
def g():
    x += 1
try:
    g()
except UnboundLocalError as e:
    print('augassign', e)
def outer():
    def inner():
        return y
    print(inner())
    y = 1
try:
    outer()
except NameError as e:
    print('free', e)
""",
    """
class C:
    v = 5
    def m(self):
        return v
try:
    print(C().m())
except NameError as e:
    print('class scope', e)
print([i * 2 for i in range(3)])
try:
    print(i)
except NameError as e:
    print('comp leak', e)
""",
    """
class Singleton:
    _instance = None
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance
print(Singleton() is Singleton())
class Other:
    pass
class Weird:
    def __new__(cls):
        return Other()
    def __init__(self):
        print('init should not run')
print(type(Weird()).__name__)
""",
    """
class Logged:
    def __setattr__(self, name, value):
        print('set', name, value)
        object.__setattr__(self, name, value)
    def __getattribute__(self, name):
        if name == 'secret':
            return 'hidden'
        return object.__getattribute__(self, name)
    def __delattr__(self, name):
        print('del', name)
        object.__delattr__(self, name)
obj = Logged()
obj.x = 1
print(obj.x, obj.secret)
del obj.x
print(hasattr(obj, 'x'))
""",
    """
import asyncio
async def agen():
    try:
        received = yield 1
        print('got', received)
        yield 2
    except ValueError:
        yield 99
async def main():
    ag = agen()
    print(await ag.__anext__())
    print(await ag.asend('hi'))
    print(await ag.athrow(ValueError))
    try:
        await ag.__anext__()
    except StopAsyncIteration:
        print('done')
    fresh = agen()
    try:
        await fresh.asend(5)
    except TypeError as e:
        print('asend err', e)
asyncio.run(main())
""",
    """
try:
    print(undefined_name)
except NameError as e:
    print('name err', e)
class C:
    pass
c = C()
try:
    print(c.missing)
except AttributeError as e:
    print('attr err', e)
print(getattr(c, 'missing', 'default'), hasattr(c, 'missing'))
c.x = 1
del c.x
print(hasattr(c, 'x'))
try:
    del c.x
except AttributeError as e:
    print('del err', e)
""",
    """
class A:
    pass
class B(A):
    x = 1
b = B()
b.y = 2
print([c.__name__ for c in B.__mro__], B.__base__.__name__)
print(b.__class__.__name__, b.__dict__, B.__dict__['x'])
print(sorted(k for k in vars(B) if not k.startswith('__')),
      'x' in dir(b), 'y' in dir(b))
""",
    """
class Box:
    def __init__(self):
        self._v = 1
    @property
    def v(self):
        return self._v
    @v.deleter
    def v(self):
        print('deleter')
        self._v = None
box = Box()
del box.v
print(box.v)
""",
    """
class Meta(type):
    def __getattr__(cls, name):
        return 'meta fallback ' + name
class C(metaclass=Meta):
    x = 1
print(C.x, C.missing)
""",
    """
from abc import ABC, abstractmethod
class Shape(ABC):
    @abstractmethod
    def area(self):
        pass
class Square(Shape):
    def __init__(self, side):
        self.side = side
    def area(self):
        return self.side * self.side
print(Square(3).area())
try:
    Shape()
except TypeError as e:
    print('abstract', e)
""",
    """
from enum import Enum
class Color(Enum):
    RED = 1
    BLUE = 2
print(Color.RED, Color.RED.value, list(Color), Color['BLUE'])
""",
    """
x: int = 5
y: str
print(x, sorted(__annotations__))
class C:
    a: int
    b: str = 'hi'
print(sorted(C.__annotations__), C.b)
def f():
    z: UndefinedName = 3
    return z
print(f())
""",
    """
class Meta(type):
    @classmethod
    def __prepare__(mcls, name, bases, **kw):
        print('prepare', name, kw)
        return {}
    def __new__(mcls, name, bases, ns, **kw):
        print('new kw', kw)
        return super().__new__(mcls, name, bases, ns)
class C(metaclass=Meta, flavor='vanilla'):
    x = 1
print(C.x)
""",
    # bytecode VM subset (v0.6.0): these function bodies run on the
    # stack VM, so they must match CPython exactly there too
    """
def classify(n):
    total = 0
    i = 0
    while i < n:
        i += 1
        if i % 3 == 0:
            continue
        total += i
    else:
        total += 1000
    for j in range(n):
        if j == 4:
            break
        total += j * j
    else:
        total += 10000
    return total
print(classify(10), classify(3))
""",
    """
calls = []
def probe(x):
    calls.append(x)
    return x
def check():
    return probe(1) < probe(2) < probe(2) < probe(9)
print(check(), calls)
def short():
    return 0 or '' or 'fallback', 5 and 0, None and probe(99)
print(short(), calls)
""",
    """
def swap_ops(xs):
    a, (b, *rest) = xs[0], xs[1:]
    a, b = b, a
    first = second = a + b
    xs[0] += first
    xs[-1] = second
    return a, b, rest, xs
print(swap_ops([1, 2, 3, 4]))
""",
    """
class Counter:
    def __init__(self, start):
        self.value = start
    def bump(self, step=1):
        self.value += step
        return self.value
class Loud(Counter):
    def bump(self, step=1):
        return super().bump(step) * 10
c = Loud(5)
print(c.bump(), c.bump(2), c.value)
""",
    """
def mix(a, b=2, *rest, scale=3, **kw):
    total = (a + b) * scale
    for item in rest:
        total += item
    for key in sorted(kw):
        total += kw[key]
    return total
print(mix(1), mix(1, 5, 10, 20, scale=2, x=100, y=200))
""",
    """
def outer(base):
    factor = 10
    def inner(x):
        return (x + base) * factor
    return inner(5)
print(outer(1))
""",
    """
def build(n):
    xs = [n, n + 1, n + 2]
    d = {'sum': xs[0] + xs[1], 'pair': (n, n * n)}
    label = f"n={n} sum={d['sum']:03d} {xs[1:]}"
    return label, sorted({n, n, n + 1}), d['pair'][::-1]
print(build(4))
""",
    """
def drain(xs):
    seen = []
    index = 0
    while (item := xs[index]) != 0:
        seen.append(item)
        index += 1
    assert index == 3, 'bad index'
    return seen
print(drain([7, 8, 9, 0, 10]))
def boom():
    raise ValueError('vm boom')
try:
    boom()
except ValueError as e:
    print('caught', e)
""",
    """
def unbound():
    print(x)
    x = 1
try:
    unbound()
except UnboundLocalError:
    print('unbound local')
def divide(a, b):
    return a // b, a % b
try:
    divide(1, 0)
except ZeroDivisionError as e:
    print('zero', e)
def missing():
    return undefined_global_xyz
try:
    missing()
except NameError:
    print('name error')
""",
    """
def is_even(n):
    return True if n == 0 else is_odd(n - 1)
def is_odd(n):
    return False if n == 0 else is_even(n - 1)
def shout(word, times):
    return (word.upper() + '!') * times
print(is_even(10), is_odd(7), shout('hi', 3), '%05d' % 42)
""",
    """
def tally(pairs):
    counts = {}
    for key, value in pairs:
        if key in counts:
            counts[key] += value
        else:
            counts[key] = value
    total = 0
    for index, key in enumerate(sorted(counts)):
        total += index * counts[key]
    return counts, total
print(tally([('a', 1), ('b', 2), ('a', 3)]))
""",
    """
def fallback_mix(xs):
    # try/lambda/nested def stay on the tree-walker;
    # results must be identical either way.
    def helper(v):
        return v + 1
    try:
        squares = [helper(x) * x for x in xs]
        raise RuntimeError('x')
    except RuntimeError:
        squares.append(-1)
    return squares, (lambda v: v * 2)(21)
print(fallback_mix([1, 2, 3]))
""",
    """
class Box:
    def __init__(self, items):
        self.items = items
    def __bool__(self):
        return len(self.items) > 1
    def __len__(self):
        return len(self.items)
def describe(box):
    if box and len(box) > 1:
        return 'full'
    return 'small' if not box else 'one'
print(describe(Box([])), describe(Box([1])), describe(Box([1, 2])))
""",
    """
def membership(x, xs):
    return x in xs, x not in xs, xs is xs, x is None
print(membership(2, [1, 2, 3]), membership(None, []))
def nested_loops(n):
    out = []
    for i in range(n):
        for j in range(n):
            if j > i:
                break
            out.append(i * 10 + j)
        else:
            out.append(-i)
    return out
print(nested_loops(4))
""",
    # C3 MRO (v0.7.0)
    """
class A:
    def who(self):
        return 'A'
class B(A):
    def who(self):
        return 'B>' + super().who()
class C(A):
    def who(self):
        return 'C>' + super().who()
class D(B, C):
    def who(self):
        return 'D>' + super().who()
print(D().who())
print([c.__name__ for c in D.__mro__], [c.__name__ for c in D.mro()])
print([c.__name__ for c in A.__subclasses__()])
""",
    """
class O: pass
class A(O): pass
class B(O): pass
class C(O): pass
class D(O): pass
class E(O): pass
class K1(A, B, C): pass
class K2(D, B, E): pass
class K3(D, A): pass
class Z(K1, K2, K3): pass
print([c.__name__ for c in Z.__mro__])
class Root:
    value = 'root'
class Left(Root):
    value = 'left'
class Right(Root):
    value = 'right'
class Both(Left, Right): pass
class Both2(Right, Left): pass
print(Both.value, Both2.value)
""",
    """
class P: pass
class Q: pass
class R(P, Q): pass
class S(Q, P): pass
try:
    class T(R, S): pass
except TypeError as e:
    print('inconsistent', e)
try:
    class Dup(P, P): pass
except TypeError as e:
    print('duplicate', e)
class A: pass
class B(A): pass
try:
    class Bad(A, B): pass
except TypeError as e:
    print('redundant order', e)
class Good(B, A): pass
print([c.__name__ for c in Good.__mro__])
""",
    """
class M1(type): pass
class M2(type): pass
class X(metaclass=M1): pass
class Y(metaclass=M2): pass
try:
    class Z(X, Y): pass
except TypeError as e:
    print('inferred conflict', e)
try:
    class W(X, metaclass=M2): pass
except TypeError as e:
    print('explicit conflict', e)
class Sub(M1): pass
class V(X, metaclass=Sub): pass
print(type(V).__name__, [c.__name__ for c in M1.__mro__])
""",
    """
class MyError(Exception): pass
class A: pass
class B(A, Exception): pass
print([c.__name__ for c in MyError.__mro__])
print([c.__name__ for c in B.__mro__])
print(issubclass(MyError, Exception), isinstance(MyError('x'), Exception))
class Number(int): pass
class Other(int): pass
class Both(Number, Other): pass
print([c.__name__ for c in Both.__mro__])
print(issubclass(Number, int), isinstance(Number(), int), Number.__bases__)
Dynamic = type('Dynamic', (), {})
print([c.__name__ for c in Dynamic.__mro__], Dynamic.__bases__)
""",
    """
for label, bases in [('int,str', (int, str)), ('bool', (bool,)),
                     ('range', (range,)), ('nonclass', (5,)),
                     ('object,Exception', (object, Exception))]:
    try:
        type('C', bases, {})
        print(label, 'ok')
    except TypeError as e:
        print(label, 'TypeError:', e)
class S:
    __slots__ = ('x',)
class S2:
    __slots__ = ('y',)
for label, bases in [('slots,slots', (S, S2)),
                     ('slots,Exception', (S, Exception))]:
    try:
        type('C', bases, {})
        print(label, 'ok')
    except TypeError as e:
        print(label, 'TypeError:', e)
""",
    # dataclasses (implemented in Pyroboros itself; the host module
    # cannot process interpreted classes)
    """
from dataclasses import (dataclass, field, fields, is_dataclass,
                         asdict, astuple, replace)
from typing import ClassVar
@dataclass
class Point:
    x: int
    y: int = 5
    tags: list = field(default_factory=list)
    kind: ClassVar[str] = "point"
p = Point(1)
print(p, p.kind, Point.y, is_dataclass(Point), is_dataclass(p),
      is_dataclass(1))
print([f.name for f in fields(Point)], fields(Point)[0].type,
      fields(Point)[1].default)
print(asdict(p), astuple(p), replace(p, x=9))
print(Point(1) == Point(1), Point(1) != Point(2),
      Point.__match_args__)
match p:
    case Point(x=1, y=y):
        print("matched", y)
""",
    """
from dataclasses import dataclass, field, FrozenInstanceError
@dataclass(frozen=True, order=True)
class Temp:
    value: float
    label: str = field(default="c", compare=False)
print(Temp(20) < Temp(30), Temp(20, "a") == Temp(20, "b"),
      hash(Temp(20)) == hash(Temp(20, "z")),
      sorted([Temp(3), Temp(1)]))
t = Temp(10)
try:
    t.value = 11
except FrozenInstanceError as e:
    print("frozen:", e)
try:
    del t.value
except AttributeError as e:
    print("frozen del:", e)
@dataclass(frozen=True)
class FrozenChild(Temp):
    extra: int = 0
print(FrozenChild(5), hash(FrozenChild(5)) == hash(FrozenChild(5)))
""",
    """
from dataclasses import dataclass, field, fields, replace, InitVar, KW_ONLY
@dataclass
class Base:
    a: int = 1
    b: int = 2
@dataclass
class Child(Base):
    b: int = 20
    c: int = 3
print(Child(), Child(9), [f.name for f in fields(Child)])
@dataclass
class WithInitVar:
    x: int
    scale: InitVar[int] = 10
    total: int = field(init=False, default=0)
    def __post_init__(self, scale):
        self.total = self.x * scale
w = WithInitVar(3)
print(w, w.total, [f.name for f in fields(WithInitVar)],
      replace(w, x=4))
try:
    replace(w, total=1)
except ValueError as e:
    print("replace:", e)
@dataclass(kw_only=True)
class Kw:
    a: int
    b: int = 2
print(Kw(a=1))
@dataclass
class KwMarker:
    a: int
    _: KW_ONLY
    b: int
    c: int = 3
print(KwMarker(1, b=2))
""",
    """
from dataclasses import dataclass, field, asdict, astuple, make_dataclass
@dataclass(slots=True)
class Slotty:
    x: int = 1
    y: list = field(default_factory=list)
s = Slotty()
print(s, hasattr(s, "__dict__"))
try:
    s.z = 1
except AttributeError as e:
    print("slots:", e)
@dataclass
class Inner:
    v: int
@dataclass
class Outer:
    inner: Inner
    items: list = field(default_factory=list)
print(asdict(Outer(Inner(1), [Inner(2)])), astuple(Outer(Inner(1))))
@dataclass
class Node:
    next: object = None
n = Node()
n.next = n
print(n)
Dyn = make_dataclass("Dyn", [("x", int), ("y", int, 7)])
print(Dyn(1), Dyn(1, 2))
""",
    """
from dataclasses import dataclass, field
@dataclass
class Point:
    x: int
    y: int = 5
for bad in [lambda: Point(), lambda: Point(1, 2, 3),
            lambda: Point(1, z=2), lambda: Point(1, x=2)]:
    try:
        bad()
    except TypeError as e:
        print("TypeError:", e)
try:
    hash(Point(1))
except TypeError as e:
    print("unhashable:", e)
try:
    @dataclass
    class Bad:
        xs: list = []
except ValueError as e:
    print("mutable:", e)
try:
    @dataclass
    class BadOrder:
        a: int = 1
        b: int = 2
    @dataclass
    class BadChild(BadOrder):
        c: int
except TypeError as e:
    print("non-default:", e)
""",
    """
from dataclasses import dataclass, field, fields
from typing import ClassVar
@dataclass(eq=False)
class Identity:
    x: int
one = Identity(1)
print(one == Identity(1), hash(one) == hash(one))
@dataclass
class Secret:
    name: str
    password: str = field(repr=False, metadata={"sensitive": True})
print(Secret("a", "hunter2"), fields(Secret)[1].metadata)
@dataclass
class Custom:
    x: int = 1
    def __repr__(self):
        return "custom!"
print(Custom(), Custom(5))
@dataclass
class Quoted:
    x: "int"
    y: ClassVar[int] = 3
print(Quoted(1), Quoted.y, [f.name for f in fields(Quoted)])
class Plain:
    def __class_getitem__(cls, item):
        return ("generic", cls.__name__, item.__name__
                if hasattr(item, "__name__") else item)
print(Plain[int])
""",
    # bytecode widening (v0.9.0): starred/** calls, unpacking
    # displays and subscript augassign now run on the stack VM
    """
def add(a, b, c=0):
    return a + b + c
def run():
    xs = [1, 2]
    kw = {"c": 10}
    print(add(*xs, **kw), add(1, *[2], c=3), add(*[1, 2], **{}))
    print(add(*range(2), **{"c": 5}))
    parts = ["x", "y"]
    print("-".join([*parts, "z"]), max(*[3, 9, 4]))
run()
""",
    """
def target(a, b=2, *rest, scale=1, **kw):
    return (a + b + sum(rest)) * scale, sorted(kw.items())
def wrap(*args, **kwargs):
    return target(*args, **kwargs)
print(wrap(1, 2, 3, 4, scale=10, x=5))
print(wrap(*[7], **{"b": 8, "scale": 2}))
""",
    """
calls = []
def probe(x):
    calls.append(x)
    return x
def build():
    xs = [probe(1), *probe([2, 3]), probe(4)]
    pair = (probe(5), *[6, 7])
    bag = sorted({1, *[2, 2, 3], 4})
    d = {"a": probe(8), **{"b": 9, "a": 10}, "c": 11}
    return xs, pair, bag, d
print(build())
print(calls)
print([*range(3), *"ab"], {**{"x": 1}, "y": 2})
""",
    """
calls = []
def key(i):
    calls.append(i)
    return i
def bump():
    xs = [10, 20, 30]
    xs[key(1)] += 5
    d = {"n": [1]}
    alias = d["n"]
    d["n"] += [2]
    xs[0:1] += [99]
    grid = [[1, 2], [3, 4]]
    grid[1][0] *= 10
    return xs, d, alias, grid
print(bump())
print(calls)
ys = [1]
ys[key(0)] += 10
print(ys, calls)
""",
    """
class Bag:
    def __init__(self, items):
        self.items = items
    def __iter__(self):
        return iter(self.items)
def collect(*args, **kw):
    return list(args), sorted(kw.items())
def run():
    bag = Bag([1, 2, 3])
    print(collect(*bag, **{"z": 26}))
    print([0, *bag, 4], tuple([*bag]))
    print(sorted([*"cab"], **{"reverse": True}))
run()
""",
    """
def add(a, b):
    return a + b
def bad_star():
    return add(*5)
def bad_kw():
    return add(**[("a", 1)])
def bad_list():
    return [*5]
def bad_dict():
    return {**5}
for fn in [bad_star, bad_kw, bad_list, bad_dict]:
    try:
        fn()
    except TypeError:
        print("TypeError")
""",
    # bytecode widening (v0.10.0): list/set/dict comprehensions are
    # inlined on the stack VM with their own scope; generator
    # expressions and async comprehensions stay on the tree-walker
    """
def build(xs):
    squares = [x * x for x in xs if x % 2 == 0]
    pairs = [(a, b) for a in xs for b in xs if b > a]
    table = {x: x * x for x in xs}
    mods = sorted({x % 3 for x in xs})
    labelled = [label + str(n) for label, n in [("a", 1), ("b", 2)]]
    return squares, pairs, table, mods, labelled
print(build([1, 2, 3, 4]))
""",
    """
def shadow(xs):
    x = 99
    ys = [x * 2 for x in xs if x > 1]
    return ys, x
print(shadow([1, 2, 3]))
def first_iter():
    xs = [[1, 2], [3]]
    return [x for x in xs]
print(first_iter())
def leak():
    out = [q for q in range(3)]
    return out, q
try:
    print(leak())
except NameError:
    print("no leak")
def later_iter():
    y = [7, 8]
    return [x + y for x in [1, 2] for y in y]
try:
    print(later_iter())
except UnboundLocalError:
    print("later unbound")
def early_if():
    return [y for x in [1] if y for y in [2]]
try:
    print(early_if())
except UnboundLocalError:
    print("early unbound")
""",
    """
def nested():
    return [([x + 100 for x in ys], x)
            for x in [1, 2] for ys in [[x, x + 1]]]
print(nested())
def flatten():
    return [x for x in [[1, 2], [3]] for x in x]
print(flatten())
def grid():
    return [[a * 10 + b for b in range(3) if b != a]
            for a in range(3)]
print(grid())
def deep():
    return {k: [v * 2 for v in vs]
            for k, vs in [("a", [1, 2]), ("b", [3])]}
print(deep())
""",
    """
calls = []
def probe(v):
    calls.append(v)
    return v
def order():
    return [probe(x) + probe(y)
            for x in probe([1, 2]) if probe(x > 1)
            for y in probe([10]) if probe(True)]
print(order(), calls)
def walrus():
    total = 0
    out = [(total := total + n) for n in range(4)]
    evens = [n for n in range(6) if (half := n // 2) > 1]
    return out, total, evens, half
print(walrus())
""",
    """
def bad_unpack():
    return [a + b for a, b in [(1, 2), (3,)]]
def bad_iter():
    return [x for x in 5]
def bad_elt():
    return [10 // x for x in [2, 0]]
def bad_key():
    return {[x]: x for x in [1]}
for fn in [bad_unpack, bad_iter, bad_elt, bad_key]:
    try:
        fn()
    except (ValueError, TypeError, ZeroDivisionError) as e:
        print(type(e).__name__)
calls = []
def probe(v):
    calls.append(v)
    return v
def lazy():
    gen = (probe(x) for x in [1, 2, 3])
    print("before", calls)
    print(next(gen), calls, list(gen))
    fns = [lambda: x for x in range(3)]
    print([f() for f in fns])
lazy()
""",
    """
factor = 100
def outer(base):
    scale = 10
    def inner(xs):
        return [x * scale + base + factor for x in xs]
    return inner([1, 2])
print(outer(5))
class C:
    vals = [1, 2, 3]
    doubled = [v * 2 for v in vals]
    def method(self, xs):
        return [x + len(self.vals) for x in xs if x != 2]
print(C.doubled, C().method([1, 2, 3]))
def rec(n):
    return [rec(i) for i in range(n)] if n else []
print(rec(3))
import asyncio
async def agen():
    for i in range(3):
        yield i
async def amain():
    return [x * 2 async for x in agen()]
print(asyncio.run(amain()))
""",
    # bytecode widening (v0.11.0): try/except/else/finally and with
    # run on the stack VM (handler stack for exceptions, finally
    # bodies and __exit__ calls inlined on return/break/continue)
    """
def f(n):
    try:
        r = 10 // n
    except ZeroDivisionError:
        return "div0"
    else:
        r += 1
    finally:
        print("fin", n)
    return r
print(f(2), f(0))
def g(n):
    out = []
    for i in range(n):
        try:
            if i % 2:
                raise ValueError(i)
            out.append(i)
        except ValueError as e:
            out.append(("odd", e.args[0]))
        else:
            out.append(("even", i))
        finally:
            out.append(("fin", i))
    return out
print(g(4))
""",
    """
log = []
class CM:
    def __init__(self, name, fail=False):
        self.name = name
        self.fail = fail
    def __enter__(self):
        log.append(("enter", self.name))
        if self.fail:
            raise RuntimeError("enter fail")
        return self.name
    def __exit__(self, t, v, tb):
        log.append(("exit", self.name,
                    t.__name__ if t else None))
        return t is ValueError
def f():
    for i in range(5):
        try:
            with CM("a") as a, CM("b") as b:
                if i == 1:
                    continue
                if i == 2:
                    raise ValueError("suppressed")
                if i == 3:
                    break
                log.append((i, a, b))
        finally:
            log.append(("fin", i))
    with CM("c"):
        return "ret"
print(f(), log)
log.clear()
def g():
    with CM("x") as x, CM("y", True) as y:
        log.append("body")
try:
    g()
except RuntimeError as e:
    print(e, log)
""",
    """
def f():
    e = "outer"
    try:
        raise ValueError("v")
    except ValueError as e:
        print("caught", e)
    try:
        print(e)
    except UnboundLocalError:
        print("handler name deleted")
    try:
        return "no"
    finally:
        print("finally on return")
    return "yes"
print(f())
def g():
    for i in range(3):
        try:
            for j in range(3):
                return ("ret", i, j)
        finally:
            break
    return "finally break wins"
print(g())
def h():
    try:
        raise KeyError("k")
    finally:
        raise
try:
    h()
except KeyError as e:
    print("bare raise in finally", e)
""",
    """
class MyErr(Exception):
    pass
def f(n):
    try:
        if n == 0:
            raise MyErr("mine")
        if n == 1:
            return [1][5]
        return int("zz")
    except (IndexError, ValueError) as e:
        return type(e).__name__
print(f(1), f(2))
try:
    print(f(0))
except MyErr as e:
    print("unmatched reraised", e)
def g():
    try:
        raise ValueError("inner")
    except ValueError as e:
        raise MyErr("outer") from e
try:
    g()
except MyErr as e:
    print(e, type(e.__cause__).__name__, e.__suppress_context__)
def h():
    try:
        raise ValueError("v")
    except UndefinedName:
        return "no"
    finally:
        print("fin")
try:
    h()
except NameError:
    print("handler type raised")
""",
    """
class Box:
    pass
def f():
    xs = [1, 2, 3]
    d = {"a": 1}
    b = Box()
    b.v = 5
    x = y = 10
    del xs[0], d["a"], b.v, x, y
    try:
        print(x)
    except UnboundLocalError:
        print("x gone")
    try:
        del xs[10]
    except IndexError:
        print("index")
    try:
        del x
    except UnboundLocalError:
        print("unbound del")
    return xs, d, hasattr(b, "v")
print(f())
import contextlib
def g():
    out = []
    with contextlib.suppress(ValueError, KeyError):
        raise KeyError("k")
    out.append("suppressed")
    with contextlib.nullcontext((1, 2)) as (p, q):
        out.append((p, q))
    return out
print(g())
""",
    """
def f():
    out = []
    i = 0
    while i < 4:
        i += 1
        try:
            if i == 2:
                continue
            if i == 3:
                raise ValueError("v3")
            out.append(i)
        except ValueError:
            out.append("caught")
        finally:
            out.append(("fin", i))
    return out
print(f())
def g():
    try:
        raise ValueError("first")
    finally:
        raise KeyError("second")
try:
    g()
except KeyError as e:
    print("finally replaces", e)
def h(n):
    try:
        try:
            raise ValueError("inner")
        except ValueError:
            if n:
                raise
            return "handled"
    except ValueError as e:
        return ("outer", str(e))
print(h(0), h(1))
""",
    # bytecode widening (v0.12.0): imports and global/nonlocal
    # inside plain functions run on the VM
    """
def f():
    import math
    import os.path
    import os.path as path
    from math import sqrt, pi
    from collections import Counter
    return (math.floor(3.7), os.path.basename("/a/b.txt"),
            path.join("a", "b"), sqrt(16), round(pi, 2),
            Counter("aab")["a"])
print(f())
def g():
    out = []
    for name in ["math", "no_such_module_xyz"]:
        try:
            if name == "math":
                import math as mod
            else:
                import no_such_module_xyz as mod
            out.append(mod.floor(1.9))
        except ModuleNotFoundError:
            out.append("missing")
        finally:
            out.append("fin")
    return out
print(g())
""",
    """
import contextlib
counter = 0
def bump():
    global counter, created, a, b, i, w
    counter += 1
    created = counter * 10
    a, b = 1, 2
    for i in range(3):
        pass
    with contextlib.nullcontext(9) as w:
        pass
    return (counter := counter + w)
print(bump(), counter, created, a, b, i, w)
def clear():
    global created
    del created
clear()
try:
    print(created)
except NameError:
    print("created deleted")
""",
    """
def outer():
    count = 0
    def inc():
        nonlocal count
        count += 1
        return count
    def get():
        return count
    def reset():
        nonlocal count
        del count
    def revive(value):
        nonlocal count
        count = value
    return inc, get, reset, revive
inc, get, reset, revive = outer()
print(inc(), inc(), get())
reset()
try:
    print(get())
except NameError:
    print("deleted")
revive(10)
print(get(), inc())
""",
    """
def load():
    global math
    import math
    from xml import etree
    from dataclasses import dataclass
    return etree, dataclass
etree, dataclass = load()
print(math.floor(2.9), etree.__name__)
@dataclass
class Point:
    x: int
    y: int = 5
print(Point(1), Point(1, 2))
def outer():
    mod = None
    def load_local():
        nonlocal mod
        import math as mod
        return mod.floor(3.7)
    print(load_local(), mod.ceil(0.1))
outer()
""",
    """
e = "outer"
def f():
    global e
    try:
        raise ValueError("v")
    except ValueError as e:
        print("in", e)
    try:
        print("after", e)
    except NameError:
        print("after gone")
f()
try:
    print(e)
except NameError:
    print("e deleted")
def g():
    global e
    try:
        raise ValueError("v")
    except ValueError as e:
        return str(e)
print(g())
try:
    print(e)
except NameError:
    print("gone after return")
def outer():
    err = "outer"
    def h():
        nonlocal err
        try:
            raise ValueError("v")
        except ValueError as err:
            print("in", err)
            raise RuntimeError("again")
    try:
        h()
    except RuntimeError:
        print("caught again")
    try:
        print(err)
    except NameError:
        print("err deleted")
outer()
def gen():
    global e
    try:
        raise ValueError("v")
    except ValueError as e:
        yield str(e)
print(list(gen()))
try:
    print(e)
except NameError:
    print("gen e deleted")
""",
    """
calls = 0
class Svc:
    def run(self, x):
        global calls
        import math
        from math import ceil
        calls += 1
        return math.floor(x), ceil(x)
svc = Svc()
print(svc.run(2.9), svc.run(3.1), calls)
cache = {}
def fib(n):
    global calls
    calls += 1
    if n not in cache:
        cache[n] = n if n < 2 else fib(n - 1) + fib(n - 2)
    return cache[n]
print(fib(10), calls)
""",
    # bytecode widening (v0.13.0): match statements inside plain
    # functions run on the VM (subject/guard/body compiled, pattern
    # test reuses the evaluator's matcher, captures land in slots
    # or the global/nonlocal namespace before the guard runs)
    """
def classify(value):
    match value:
        case True:
            return "true"
        case 1:
            return "one"
        case None:
            return "none"
        case 2 | 3 as n if n == 3:
            return ("three", n)
        case 2 | 3 as n:
            return ("small", n)
        case "hi":
            return "greeting"
        case _:
            return "other"
print([classify(v) for v in [True, 1, None, 3, 2, "hi", 9.5]])
def guard_bindings(value):
    match value:
        case [x] if x > 100:
            return ("big", x)
        case [y] if False:
            return "never"
        case _:
            return ("fell through", x, y)
print(guard_bindings([42]))
""",
    """
def shape(value):
    match value:
        case [[a, b], [c]]:
            return ("nested", a, b, c)
        case [first, *middle, last]:
            return ("seq", first, middle, last)
        case {"kind": "point", "x": x, "y": y, **rest}:
            return ("point", x, y, rest)
        case {"kind": kind}:
            return ("kind", kind)
        case _:
            return ("other", value)
print(shape([1, 2, 3, 4]))
print(shape({"kind": "point", "x": 1, "y": 2, "z": 3}))
print(shape({"kind": "line", "extra": 9}))
print(shape([[1, 2], [3]]))
print(shape("text"))
print(shape([]))
""",
    """
class Point:
    __match_args__ = ("x", "y")
    def __init__(self, x, y):
        self.x = x
        self.y = y
class Color:
    RED = 1
    BLUE = 2
def describe(value, wanted=Color.BLUE):
    match value:
        case Point(0, y):
            return ("on y", y)
        case Point(x=x, y=y) if x == y:
            return ("diagonal", x)
        case Point():
            return "point"
        case Color.RED:
            return "red"
        case int() as n:
            return ("int", n)
        case str() as s:
            return ("str", s)
        case _:
            return "other"
print(describe(Point(0, 5)), describe(Point(3, 3)))
print(describe(Point(1, 2)), describe(1), describe(7))
print(describe("hey"), describe(2.5))
def local_class():
    class Box:
        __match_args__ = ("item",)
        def __init__(self, item):
            self.item = item
    limit = 10
    def check(value):
        match value:
            case Box(item) if item > limit:
                return ("over", item)
            case Box(item):
                return ("under", item)
            case _:
                return "not a box"
    return check(Box(20)), check(Box(5)), check(20)
print(local_class())
""",
    """
captured = None
def store(value):
    global captured
    match value:
        case [captured]:
            return "stored"
        case _:
            return "ignored"
print(store([99]), captured)
print(store("nope"), captured)
def outer():
    seen = []
    def visit(value):
        nonlocal seen
        match value:
            case [head, *tail]:
                seen = seen + [head]
                return visit(tail) if tail else seen
            case _:
                return seen
    return visit([1, 2, 3])
print(outer())
""",
    """
calls = []
def subject():
    calls.append(1)
    return [10, 20]
def run():
    out = []
    for value in [[1], [2, 3], "skip", [4], "stop"]:
        match value:
            case "skip":
                continue
            case "stop":
                break
            case [x]:
                out.append(("one", x))
            case [x, y]:
                match x + y:
                    case 5:
                        out.append("five")
                    case total:
                        out.append(("sum", total))
            case _:
                out.append("other")
    match subject():
        case [a, b] if (total := a + b) > 0:
            out.append(("subject", total, len(calls)))
    try:
        match [7]:
            case [n]:
                raise ValueError(n)
    except ValueError as e:
        out.append(("caught", e.args[0]))
    finally:
        out.append("finally")
    return out
print(run())
def shadow(x):
    match [x + 1]:
        case [x]:
            return x
print(shadow(41))
""",
    """
def tree_sum(node):
    match node:
        case int() as n:
            return n
        case [left, right]:
            return tree_sum(left) + tree_sum(right)
        case {"value": value, "kids": kids}:
            return value + sum(tree_sum(kid) for kid in kids)
        case _:
            return 0
print(tree_sum([[1, 2], [3, [4, 5]]]))
print(tree_sum({"value": 10, "kids": [1, {"value": 2, "kids": []}]}))
def fib(n):
    match n:
        case 0 | 1:
            return n
        case _:
            return fib(n - 1) + fib(n - 2)
print([fib(i) for i in range(10)])
""",
    # nested def/lambda on the VM (v0.14.0): captured locals live
    # in a shared cell, so closures see later writes and nonlocal
    # writes are seen by the enclosing function
    """
def counter(start):
    def inc():
        nonlocal start
        start += 1
        return start
    def get():
        return start
    return inc, get
inc, get = counter(10)
print(inc(), inc(), get())
inc2, get2 = counter(0)
print(inc2(), get())
def outer():
    funcs = []
    x = 0
    for i in range(3):
        x = i * 10
        funcs.append(lambda: x)
    return [f() for f in funcs], x
print(outer())
def walk(n):
    total = n
    def deeper(k):
        nonlocal total
        if k:
            total += walk(k - 1)
        return total
    return deeper(n - 1) if n else total
print(walk(5))
""",
    """
calls = []
def dec(name):
    calls.append('eval ' + name)
    def wrap(fn):
        calls.append('apply ' + name)
        def inner(*a, **k):
            text, seen, read = fn(*a, **k)
            return text + name, seen, read
        return inner
    return wrap
def outer():
    suffix = '!'
    x = 5
    @dec('a')
    @dec('b')
    def greet(who='world', seen=x, read=lambda: x):
        return 'hi ' + who + suffix, seen, read()
    x = 9
    return greet()
print(outer(), calls)
""",
    """
import contextlib
def outer():
    results = []
    try:
        raise ValueError('x')
    except ValueError as e:
        def read():
            return str(e)
        results.append(read())
    with contextlib.nullcontext(5) as v:
        def read_v():
            return v
        results.append(read_v())
    match [42]:
        case [n]:
            def read_n():
                return n
            results.append(read_n())
    return results
print(outer())
def handler_cell():
    e = 'before'
    def read():
        return e
    try:
        raise ValueError('boom')
    except ValueError as e:
        print('inside', read())
    try:
        print(read())
    except NameError as err:
        print('after', err)
handler_cell()
""",
    """
def outer():
    x = 1
    def read():
        return x
    print(read())
    del x
    try:
        read()
    except NameError as e:
        print('name error', e)
    x = 2
    print(read())
outer()
def match_cell():
    limit = 10
    result = None
    def check(value):
        nonlocal result
        match value:
            case [limit]:
                result = 'at limit'
            case [n] if n > limit:
                result = 'over'
            case _:
                result = 'under'
        return result
    return check([10]), check([20]), check([3]), limit
print(match_cell())
""",
    """
def outer():
    global made
    def made():
        return 7
    count = 0
    def middle():
        nonlocal count
        def count():
            return 'shadow'
        return count
    fn = middle()
    return fn(), callable(count)
print(outer(), made())
class A:
    def who(self):
        return 'A'
class B(A):
    def who(self):
        def inner():
            try:
                return super().who()
            except RuntimeError as e:
                return 'runtime: ' + str(e)
        return inner() + '/' + super().who()
print(B().who())
class C(A):
    def who(self):
        super = lambda: 'explicit'
        def inner():
            return super()
        return inner()
print(C().who())
class D(A):
    def who(self):
        try:
            print(super)
        except UnboundLocalError as e:
            print('unbound', e)
        super = 5
        return super
print(D().who())
""",
    """
def outer():
    x = 5
    def make():
        class C:
            y = x + 1
            def m(self):
                return x * 2
        return C
    C = make()
    return C.y, C().m()
print(outer())
def a():
    x = 1
    def b():
        def c():
            nonlocal x
            x += 10
            return x
        return c
    fn = b()
    print(fn(), x)
    x = 100
    print(fn())
a()
""",
    """
def outer():
    base = 100
    def gen():
        yield base + 1
        yield base + 2
    return list(gen())
print(outer())
import asyncio
def outer2():
    base = 7
    async def coro():
        return base * 6
    return asyncio.run(coro())
print(outer2())
def factorials():
    factor = 3
    funcs = [lambda v=v: v * factor for v in range(3)]
    factor = 10
    return [f() for f in funcs]
print(factorials())
""",
    # nested class on the VM (v0.15.0): the class body runs over
    # the cell Env, so it reads enclosing locals, methods capture
    # them with late binding, and nonlocal writes are shared
    """
def make(start):
    count = start
    class Counter:
        label = 'count=' + str(count)
        def inc(self):
            nonlocal count
            count += 1
            return count
        def get(self):
            return count
    count = 100
    return Counter
C = make(1)
c = C()
print(C.label, c.get(), c.inc(), c.inc())
print(C.__qualname__, C.inc.__qualname__)
print(make(5)().get(), c.get())
def outer():
    x = 10
    class C:
        x = 2
        y = x + 1
        def m(self, a=y, b=x):
            return a, b, x
    classes = []
    for i in range(3):
        class D:
            n = i
            def get(self):
                return i
        classes.append(D)
    i = 99
    return C.y, C().m(), [(d.n, d().get()) for d in classes]
print(outer())
""",
    """
calls = []
def dec(name):
    calls.append('eval ' + name)
    def wrap(cls):
        calls.append('apply ' + name)
        cls.tag = name
        return cls
    return wrap
class Base:
    def who(self):
        return 'base'
def outer():
    suffix = '!'
    @dec('a')
    @dec('b')
    class C(Base):
        def who(self):
            return super().who() + suffix
    return C
C = outer()
print(C().who(), C.tag, calls, issubclass(C, Base))
class Meta(type):
    @classmethod
    def __prepare__(mcls, name, bases, **kw):
        print('prepare', name, kw)
        return {'seed': kw.get('seed', 0)}
    def __new__(mcls, name, bases, ns, **kw):
        print('new', name,
              sorted(k for k in ns if not k.startswith('__')))
        return super().__new__(mcls, name, bases, ns)
class Root:
    def __init_subclass__(cls, **kw):
        print('init_subclass', cls.__name__, kw)
def build():
    factor = 3
    class D(Root, metaclass=Meta, seed=7, extra='x'):
        value = seed * factor
    return D
print(build().value)
""",
    """
made = None
def outer():
    global made
    class made:
        pass
    count = 0
    def middle():
        nonlocal count
        class count:
            pass
        return count
    cls = middle()
    return cls.__name__, callable(count)
print(outer(), made.__name__)
def outer2():
    state = 'before'
    class C:
        nonlocal state
        state = 'set in body'
        x = state
    first = C
    del C
    class C:
        pass
    return state, first.x, first is C
print(outer2())
""",
    """
def outer():
    base = 5
    class Outer:
        class Inner:
            value = base + 1
            def get(self):
                return base * 2
        def build(self, v):
            class Local:
                result = v * base
                def get(self):
                    return v + base
            return Local
    local = Outer().build(3)
    return (Outer.Inner.value, Outer.Inner().get(),
            local.result, local().get(),
            Outer.Inner.__qualname__, local.__qualname__)
print(outer())
def f():
    def g():
        pass
    class C:
        def m(self):
            class D:
                pass
            return D.__qualname__
        lam = lambda self: 1
    return (g.__qualname__, C.__qualname__, C.m.__qualname__,
            C.lam.__qualname__, C().m(),
            (lambda: 1).__qualname__)
print(f())
""",
    """
def outer():
    log = []
    try:
        class C:
            x = 1
            raise ValueError('boom')
    except ValueError as e:
        log.append(str(e))
    finally:
        log.append('fin')
    out = []
    i = 0
    while i < 5:
        i += 1
        if i == 2:
            continue
        class D:
            n = i
        out.append(D.n)
        if i == 4:
            break
    else:
        out.append('else')
    return log, out
print(outer())
def make(n):
    class C:
        depth = n
        def child(self):
            return make(n - 1) if n else None
    return C
c = make(2)
print(c.depth, c().child().depth, c().child()().child().depth)
""",
    """
from dataclasses import dataclass
def outer():
    factor = 10
    class C:
        import math
        root = math.sqrt(16)
        vals = [i * factor for i in range(3)]
        total = sum(vals)
        fns = [lambda v=v: v + factor for v in range(2)]
        if (n := len(vals)) > 2:
            big = n
    @dataclass
    class Point:
        x: int
        y: int = 5
        def scaled(self):
            return (self.x + self.y) * factor
    class S:
        __slots__ = ('a',)
        kind: str = 's'
    s = S()
    s.a = 3
    match Point(1):
        case Point(x=1):
            matched = 'yes'
        case _:
            matched = 'no'
    return (C.root, C.vals, C.total, [f() for f in C.fns],
            C.big, Point(1), Point(1).scaled(), s.a,
            S.__annotations__['kind'].__name__, matched)
print(outer())
""",
    # the implicit __class__ cell, like CPython: methods and
    # closures inside them see the defining class (shadowing a
    # global), a comprehension directly in the class body does
    # not, and the cell is unbound while the body still runs
    """
__class__ = 'global'
class A:
    def m(self):
        def inner():
            return __class__.__name__
        return inner(), [__class__.__name__ for _ in range(1)]
    f = lambda self: __class__.__name__
    vals = [__class__ for _ in range(1)]
print(A().m(), A().f(), A.vals)
def outer():
    class B:
        def m(self):
            class Inner:
                x = __class__.__name__
            return Inner.x
    class C:
        def m(self):
            return __class__
        try:
            x = m(object())
        except NameError:
            x = 'name error'
    return B().m(), C.x, C().m().__name__
print(outer())
""",
    # lambda inside a comprehension on the VM: one shared cell
    # per target for the whole comprehension, so every lambda
    # sees the last value (a default argument still captures
    # per iteration), and the target shadows a same-named local
    # without leaking into it
    """
def f():
    late = [lambda: i for i in range(3)]
    early = [lambda i=i: i for i in range(3)]
    return [g() for g in late], [g() for g in early]
print(f())
def g():
    i = 99
    y = 10
    fs = [lambda: i + y for i in range(3)]
    y = 20
    return [h() for h in fs], i
print(g())
""",
    # nested comprehensions: the outer target is one shared
    # cell, each inner comprehension execution is fresh, and
    # re-running a comprehension does not disturb old lambdas
    """
def f():
    grid = [[lambda: (i, j) for j in range(2)] for i in range(3)]
    shadow = [[lambda: i for i in range(2)] for i in range(3)]
    return ([[g() for g in row] for row in grid],
            [[g() for g in row] for row in shadow])
print(f())
def g():
    groups = []
    for k in range(3):
        groups.append([lambda: i for i in range(k + 1)])
    return [[h() for h in group] for group in groups]
print(g())
def rec(n):
    fs = [lambda: i + n for i in range(2)]
    if n:
        return [h() for h in fs], rec(n - 1)
    return [h() for h in fs]
print(rec(2))
""",
    # dict/set comprehensions, several generators with a
    # condition, tuple targets, and a lambda in a later
    # iterable or in the condition
    """
def f():
    d = {i: (lambda: i * 10) for i in range(3)}
    s = {(lambda: i) for i in range(2)}
    pairs = [lambda: (a, b) for a in range(2)
             for b in range(3) if b > a]
    tup = [lambda: x + y for x, y in [(1, 2), (3, 4)]]
    later = [g for i in range(3) for g in [lambda: i]]
    odds = [i for i in range(6) if (lambda: i % 2)()]
    return (d[0](), sorted(g() for g in s),
            [g() for g in pairs], [g() for g in tup],
            [g() for g in later], odds)
print(f())
""",
    # a lambda in a default argument captures the target, a
    # lambda parameter shadows it, and a nested lambda inside
    # the element captures through both scopes
    """
def f():
    fs = [lambda g=(lambda: i): g() for i in range(3)]
    hs = [lambda i: i * 10 for i in range(3)]
    nested = [lambda: (lambda: i * 2) for i in range(3)]
    deep = [lambda: [lambda: i + j for j in range(2)]
            for i in range(3)]
    return ([g() for g in fs], [g(5) for g in hs],
            [g()() for g in nested],
            [[g() for g in h()] for h in deep])
print(f())
""",
    # reading a later target before its generator binds it is
    # a NameError from the lambda, and __qualname__ does not
    # grow a comprehension segment
    """
def f():
    try:
        return [i for i in range(1) if (lambda: j)()
                for j in range(2)]
    except NameError as e:
        return type(e).__name__
print(f())
def h():
    return [lambda: i for i in range(2)]
print([g() for g in h()], h()[0].__qualname__)
class C:
    def m(self):
        return [lambda: i for i in range(2)]
print([g() for g in C().m()], C().m()[0].__qualname__)
""",
    # global/nonlocal names alongside a captured target, a
    # walrus binding the function, and a lambda that captures
    # only a function local (no target cell needed)
    """
i = 'global'
def f():
    global i
    fs = [lambda: i for i in range(3)]
    return [g() for g in fs], i
print(f(), i)
def outer():
    n = 100
    def inner():
        nonlocal n
        fs = [lambda: i + n for i in range(2)]
        n = 200
        return [g() for g in fs]
    return inner(), n
print(outer())
def g():
    y = 5
    fs = [lambda: y for i in range(3)]
    y = 6
    seen = [lambda: n for i in range(3) if (n := i * 2) >= 0]
    return [h() for h in fs], [h() for h in seen], n
print(g())
""",
    # generator expressions on the VM: the outermost iterable
    # (and iter()) run eagerly at creation, the element stays
    # lazy, enclosing locals are read late, and the target
    # shadows a same-named local without leaking
    """
log = []
def src():
    log.append('src')
    return [1, 2, 3]
class It:
    def __iter__(self):
        log.append('iter')
        return iter([10, 20])
def f():
    gen = (x * 2 for x in src())
    print('created', log)
    print(next(gen), list(gen))
    gen2 = (x for x in It())
    print('created2', log, list(gen2))
f()
gen = (x for x in src())
print('module created', log, list(gen))
def h():
    x = 99
    gen = (x + i for i in range(2))
    x = 1
    print(list(gen), x)
    print(list(i for i in range(2)))
    try:
        print(i)
    except NameError:
        print('no leak')
h()
""",
    # a walrus inside a genexp binds the containing function
    # (even through a nested comprehension), a lambda capturing
    # the target sees one shared cell, and a genexp inside a
    # comprehension or another genexp reads its target late
    """
def w():
    gen = ((y := i * 2) + y for i in range(3))
    print(list(gen), y)
    gen2 = ([(z := i) for i in range(2)] for _ in range(1))
    print(list(gen2), z)
w()
def lam():
    fns = list((lambda: i) for i in range(3))
    early = list((lambda i=i: i) for i in range(3))
    print([fn() for fn in fns], [fn() for fn in early])
    print(fns[0].__qualname__)
lam()
def nest():
    gs = [(j + i for j in range(2)) for i in range(3)]
    print([list(x) for x in gs])
    gs2 = list((j + i for j in range(2)) for i in range(3))
    print([list(x) for x in gs2])
nest()
""",
    # several generators with conditions, tuple targets, and
    # the send/throw/close protocol with exception timing
    """
def multi():
    print(list(a * b for a in range(3) for b in range(3)
               if a < b))
    print(list(x + y for x, y in [(1, 2), (3, 4)]))
    print(sum(i for i in range(10) if i % 2))
multi()
def proto():
    gen = (i for i in range(3))
    print(next(gen), gen.send(99))
    gen.close()
    try:
        next(gen)
    except StopIteration:
        print('closed')
    gen2 = (1 // i for i in [1, 0])
    print(next(gen2))
    try:
        next(gen2)
    except ZeroDivisionError:
        print('zde')
    gen3 = (i for i in range(3))
    print(next(gen3))
    try:
        gen3.throw(ValueError('x'))
    except ValueError:
        print('thrown')
proto()
""",
    # global/nonlocal names through a genexp, __class__ in a
    # method genexp, and a deleted local read late
    """
counter = 0
def glob():
    global counter
    gen = ((counter := i) for i in range(3))
    print(list(gen), counter)
    gen2 = (counter + i for i in range(2))
    counter = 100
    print(list(gen2))
glob()
print('counter', counter)
def outer():
    n = 0
    def inner():
        nonlocal n
        gen = ((n := i) for i in range(3))
        print(list(gen))
    inner()
    print('n', n)
outer()
class C:
    def name(self):
        return list(__class__.__name__ for _ in range(1))
    def m(self):
        v = 1
        gen = (v for _ in range(1))
        v = 2
        return list(gen)
print(C().name(), C().m())
def dele():
    x = 1
    gen = (x for _ in range(1))
    del x
    try:
        print(list(gen))
    except NameError as e:
        print(type(e).__name__)
dele()
""",
    # recursion gets fresh cells per activation, genexps in
    # displays/calls, and reading a later target before its
    # generator binds it
    """
def rec(n):
    gens = [(n + i for i in range(2))]
    if n:
        gens += rec(n - 1)
    return gens
print([list(g) for g in rec(2)])
def misc():
    print(list({i: i * i for i in range(x)} for x in range(3)))
    print([*(i for i in range(3))], sorted({i % 2
                                             for i in range(5)}))
    print(max(i * i for i in range(5)))
misc()
def unbound():
    try:
        print(list(i for i in range(1) if j for j in range(2)))
    except NameError as e:
        print(type(e).__name__)
    try:
        print(list((lambda: j)() for i in range(1)
                   for j in range(2)))
    except NameError as e:
        print(type(e).__name__)
unbound()
""",
    # a genexp in a class body sees the class namespace only
    # in its outermost iterable, errors in that iterable
    # raise at creation, and a custom iterable works
    """
class E:
    xs = [1, 2]
    a = list(x for x in xs)
    try:
        b = list(xs for _ in range(1))
    except NameError:
        b = 'NameError'
print(E.a, E.b)
def errs():
    try:
        gen = (x for x in 42)
        print('no error')
    except TypeError:
        print('TypeError at create')
    try:
        gen = (x for x in undefined_name_xyz)
        print('no error')
    except NameError:
        print('NameError at create')
errs()
class Countdown:
    def __init__(self, n):
        self.n = n
    def __iter__(self):
        return self
    def __next__(self):
        if self.n <= 0:
            raise StopIteration
        self.n -= 1
        return self.n
def custom():
    print(list(x * 10 for x in Countdown(3)))
custom()
""",
    # generator functions on the VM: laziness, send/return,
    # throw of a class, close, ignored GeneratorExit,
    # throw into a just-started generator
"""
log = []
def gen(n):
    log.append('started')
    total = 0
    for i in range(n):
        sent = yield total
        total += i + (sent or 0)
    return total
g = gen(4)
print('lazy', log)
print(next(g), log)
print(g.send(10))
print(list(g))
try:
    next(g)
except StopIteration as e:
    print('stop value', e.value)
def plain():
    try:
        yield 1
    except KeyError as e:
        yield ('caught', type(e).__name__)
    finally:
        print('plain finally')
g = plain()
print(next(g), g.throw(KeyError), list(g))
def bad():
    try:
        yield 1
    finally:
        yield 2
g = bad()
print(next(g))
try:
    g.close()
except RuntimeError as e:
    print('RuntimeError', e)
fresh = plain()
try:
    fresh.throw(ValueError('early'))
except ValueError as e:
    print('early throw', e)
try:
    next(fresh)
except StopIteration:
    print('closed after early throw')
""",
    # yield from delegation: send, throw, close and the
    # return value all reach the sub-iterator; sending to
    # a delegate without send is AttributeError
"""
def inner():
    received = yield 'ready'
    yield 'got ' + received
    return 99
def outer():
    result = yield from inner()
    yield ('result', result)
g = outer()
print(next(g), g.send('hi'), list(g))
def catching():
    try:
        yield 1
        yield 2
    except ValueError:
        yield 99
    finally:
        print('catching finally')
def delegating():
    result = yield from catching()
    yield ('ret', result)
g = delegating()
print(next(g), g.throw(ValueError('x')), list(g))
def closable():
    try:
        yield 1
    finally:
        print('closable finally')
def outer_close():
    yield from closable()
    yield 5
g = outer_close()
print(next(g))
g.close()
print('closed')
def from_list():
    yield from [10, 20]
g = from_list()
print(next(g))
try:
    g.send('hi')
except AttributeError as e:
    print('AttributeError', e)
""",
    # recursion via yield from, with/match/closure inside a
    # generator, yield in a finally on the return path,
    # genexps inside a generator function
"""
import contextlib
def walk(n):
    if n == 0:
        return
    yield n
    yield from walk(n - 1)
print(list(walk(4)))
def fancy(items):
    count = 0
    def bump():
        nonlocal count
        count += 1
        return count
    with contextlib.nullcontext('ctx') as tag:
        for item in items:
            match item:
                case int() as value if value > 1:
                    yield (tag, value, bump())
                case _:
                    yield (tag, 'small', bump())
    yield ('total', count)
print(list(fancy([1, 2, 3])))
def returning():
    try:
        return 5
    finally:
        yield 'from finally'
g = returning()
print(next(g))
try:
    next(g)
except StopIteration as e:
    print('returned', e.value)
def with_genexp(n):
    yield from (i * i for i in range(n))
    yield sum(i for i in range(n))
print(list(with_genexp(4)))
""",
    # generator argument binding errors raise at call time,
    # defaults/*args/kwonly, zero-argument super() in a
    # generator method, throwing a custom exception class
"""
def gen(a, b=2, *rest, scale=1):
    yield (a + b) * scale
    yield rest
print(list(gen(1, 3, 4, 5, scale=10)))
try:
    gen()
    print('no error')
except TypeError:
    print('TypeError at call')
try:
    gen(1, unknown=2)
    print('no error')
except TypeError:
    print('TypeError kwarg at call')
class Base:
    def items(self):
        yield 'base'
class Child(Base):
    def items(self):
        yield from super().items()
        yield 'child'
print(list(Child().items()))
class Boom(Exception):
    pass
def raiser():
    try:
        yield 1
    except Boom:
        yield 'boom caught'
g = raiser()
print(next(g), g.throw(Boom), list(g))
""",
    # yield from a hand-written iterator: its send/throw/
    # close are used and its StopIteration value returns
"""
class Delegate:
    def __init__(self):
        self.n = 0
    def __iter__(self):
        return self
    def __next__(self):
        self.n += 1
        if self.n > 2:
            raise StopIteration('done-value')
        return self.n
    def send(self, value):
        return ('sent', value)
    def throw(self, exc):
        return ('thrown', type(exc).__name__)
    def close(self):
        print('delegate closed')
def outer():
    result = yield from Delegate()
    yield ('result', result)
g = outer()
print(next(g), g.send('x'), g.throw(ValueError), list(g))
g = outer()
print(next(g))
g.close()
print('outer closed')
""",
    # yield in a lambda default and in a genexp's outermost
    # iterable, yield in an except handler, independent
    # activations of one generator function
"""
def defaults():
    fn = lambda value=(yield 'ask'): value * 2
    yield fn()
g = defaults()
print(next(g), g.send(21), list(g))
def outer_iter():
    yield from (x * 2 for x in (yield 'give list'))
g = outer_iter()
print(next(g))
print(g.send([1, 2, 3]), list(g))
def handler():
    try:
        raise ValueError('bad')
    except ValueError as e:
        yield str(e)
    yield 'after'
print(list(handler()))
def counter(start):
    value = start
    while True:
        value += 1
        yield value
a, b = counter(0), counter(100)
print(next(a), next(b), next(a), next(b))
""",
    # async functions and async generators on the VM (v0.19.0):
    # AWAIT parks the body thread like the tree-walker, so the
    # real asyncio drives the bytecode
"""
import asyncio
async def fib(n):
    if n < 2:
        return n
    await asyncio.sleep(0)
    return await fib(n - 1) + await fib(n - 2)
async def with_defaults(a, b=2, *rest, kw=3):
    await asyncio.sleep(0)
    return a, b, rest, kw
async def main():
    print(await fib(10))
    print(await asyncio.gather(fib(5), fib(6)))
    print(await with_defaults(1, 5, 6, 7, kw=8))
    try:
        with_defaults()
        print('no error')
    except TypeError:
        print('TypeError at call')
    total = 0
    try:
        for i in range(4):
            await asyncio.sleep(0)
            total += i
    finally:
        print('finally', total)
    return total
print(asyncio.run(main()))
""",
    # async with (suppression, return/break/continue through
    # __aexit__) and async for with else on the VM
"""
import asyncio
class CM:
    def __init__(self, suppress=False):
        self.suppress = suppress
    async def __aenter__(self):
        await asyncio.sleep(0)
        print('enter')
        return 'val'
    async def __aexit__(self, *args):
        await asyncio.sleep(0)
        print('exit', args[0].__name__ if args[0] else None)
        return self.suppress
async def agen(n):
    for i in range(n):
        yield i
async def early():
    async with CM():
        return 'early'
async def main():
    async with CM() as v:
        print('inside', v)
    async with CM(suppress=True):
        raise ValueError('x')
    print('suppressed')
    try:
        async with CM():
            raise KeyError('y')
    except KeyError:
        print('propagated')
    print(await early())
    for trial in range(2):
        async with CM():
            if trial == 0:
                continue
            break
    print('loop done')
    total = 0
    async for x in agen(4):
        total += x
    else:
        print('for else', total)
asyncio.run(main())
""",
    # async generator functions on the VM: yield + await,
    # asend/athrow/aclose, finally on close
"""
import asyncio
async def agen(n):
    try:
        for i in range(n):
            await asyncio.sleep(0)
            sent = yield i
            print('sent', sent)
    except ValueError:
        print('agen caught')
        yield 99
    finally:
        print('agen finally')
async def main():
    g = agen(3)
    print(await g.__anext__())
    print(await g.asend('hi'))
    print(await g.athrow(ValueError))
    try:
        await g.__anext__()
    except StopAsyncIteration:
        print('agen done')
    g2 = agen(5)
    print(await g2.__anext__())
    await g2.aclose()
    print('closed')
    print([x async for x in agen(3)])
asyncio.run(main())
""",
    # async comprehensions inlined on the VM: async for
    # clauses, awaited conditions, walrus, lambda capture
"""
import asyncio
async def agen(n):
    for i in range(n):
        yield i
async def double(x):
    await asyncio.sleep(0)
    return x * 2
async def main():
    print([x async for x in agen(4) if x % 2 == 0])
    print({x: await double(x) async for x in agen(3)})
    print(sorted({x % 2 async for x in agen(5)}))
    print([await double(x) for x in range(3)])
    print([x async for x in agen(5)
           if await asyncio.sleep(0, result=x % 2 == 0)])
    print([y async for x in agen(3) if (y := x * 10)])
    print('walrus y', y)
    fns = [lambda: x async for x in agen(3)]
    print([f() for f in fns])
    print([[z async for z in agen(2)] async for x in agen(2)])
asyncio.run(main())
""",
    # async generator expressions on the VM: async clause,
    # await in the element/condition, late binding of
    # enclosing locals, eager outermost iterable
"""
import asyncio
async def agen(n):
    for i in range(n):
        yield i
async def main():
    base = 100
    gen = (base + i async for i in agen(2))
    base = 200
    print([x async for x in gen])
    gen = (await asyncio.sleep(0, result=x * 2)
           for x in range(3))
    print([x async for x in gen])
    gen = (x * 2 for x in range(4)
           if await asyncio.sleep(0, result=x % 2 == 0))
    print([x async for x in gen])
    calls = []
    def probe(v):
        calls.append(v)
        return agen(2)
    gen = (x async for x in probe('outer'))
    print('eager', calls)
    print([x async for x in gen], calls)
asyncio.run(main())
""",
    # cancellation through an async with on the VM, custom
    # __await__, nested async closure, async super() method
"""
import asyncio
class CM:
    async def __aenter__(self):
        print('enter')
        return self
    async def __aexit__(self, *args):
        await asyncio.sleep(0)
        print('exit', args[0].__name__ if args[0] else None)
        return False
class Later:
    def __await__(self):
        yield from asyncio.sleep(0).__await__()
        return 7
async def cancellable():
    try:
        async with CM():
            await asyncio.sleep(10)
    except asyncio.CancelledError:
        print('cancelled inside')
        raise
async def main():
    print(await Later())
    count = 0
    async def inc():
        nonlocal count
        await asyncio.sleep(0)
        count += 1
        return count
    print(await inc(), await inc())
    class Base:
        async def fetch(self, x):
            await asyncio.sleep(0)
            return x + 1
    class Child(Base):
        async def fetch(self, x):
            return await super().fetch(x) * 10
    print(await Child().fetch(4))
    task = asyncio.create_task(cancellable())
    await asyncio.sleep(0)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        print('main saw cancel')
asyncio.run(main())
""",
    # PEP 479: StopIteration escaping a generator body becomes
    # RuntimeError (subclass and next() on an empty iterator
    # included), chained from the original; caught inside it
    # stays catchable, and a finished generator's StopIteration
    # carries no argument
    """
class MyStop(StopIteration):
    pass
def gen():
    yield 1
    raise StopIteration(42)
it = gen()
print(next(it))
try:
    next(it)
except RuntimeError as e:
    print(e, type(e.__cause__).__name__, e.__cause__.value,
          e.__suppress_context__)
try:
    next(it)
except StopIteration as e:
    print('finished', e.args, e.value)
def sub():
    yield 1
    raise MyStop(7)
it = sub()
print(next(it))
try:
    next(it)
except RuntimeError as e:
    print(e, type(e.__cause__).__name__, e.__cause__.value)
def empty():
    yield next(iter([]))
try:
    next(empty())
except RuntimeError as e:
    print(e)
def caught():
    try:
        raise StopIteration(1)
    except StopIteration:
        yield 'caught'
    yield 'after'
print(list(caught()))
def thrown():
    yield 1
    yield 2
it = thrown()
print(next(it))
try:
    it.throw(StopIteration(5))
except RuntimeError as e:
    print('throw', e)
it = thrown()
try:
    it.throw(StopIteration(5))
except StopIteration as e:
    print('unstarted throw', e.value)
def closing():
    try:
        yield 1
    finally:
        raise StopIteration(3)
it = closing()
print(next(it))
try:
    it.close()
except RuntimeError as e:
    print('close', e)
def returns_none():
    yield 1
    return None
it = returns_none()
print(next(it))
try:
    next(it)
except StopIteration as e:
    print('return None', e.args, e.value)
""",
    # PEP 479 through yield from, and a hand-written
    # sub-iterator whose send/throw/__next__ raise a
    # StopIteration subclass still supplies the return value
    """
class MyStop(StopIteration):
    pass
def inner():
    yield 1
    raise StopIteration(42)
def outer():
    yield from inner()
it = outer()
print(next(it))
try:
    next(it)
except RuntimeError as e:
    print(e)
class It:
    def __init__(self, mode):
        self.mode = mode
    def __iter__(self):
        return self
    def __next__(self):
        if self.mode == 'next':
            raise MyStop(77)
        return 1
    def send(self, value):
        raise MyStop(78)
    def throw(self, *args):
        raise MyStop(79)
def delegating(mode):
    result = yield from It(mode)
    yield ('ret', result)
print(list(delegating('next')))
it = delegating('send')
print(next(it), it.send(5))
it = delegating('throw')
print(next(it), it.throw(ValueError))
""",
    # PEP 479 in generator expressions, including one at
    # module level and a helper raising inside the element
    """
def helper():
    raise StopIteration(11)
try:
    print(list(helper() for _ in [1]))
except RuntimeError as e:
    print('module genexp', e, e.__cause__.value)
def run():
    try:
        return list(helper() for _ in [1])
    except RuntimeError as e:
        return ('function genexp', str(e))
print(run())
def gen():
    yield 1
    helper()
it = gen()
print(next(it))
try:
    next(it)
except RuntimeError as e:
    print('helper in gen', e)
""",
    # PEP 479 for coroutines: asyncio.run and a nested await
    # see RuntimeError, cancellation through a finally raising
    # StopIteration too, but throwing into a just-started
    # coroutine raises raw
    """
import asyncio
async def bad():
    raise StopIteration(1)
try:
    asyncio.run(bad())
except RuntimeError as e:
    print(e, e.__cause__.value)
async def outer():
    try:
        await bad()
    except RuntimeError as e:
        return ('outer caught', str(e))
print(asyncio.run(outer()))
async def sleeper():
    await asyncio.sleep(0)
    return 1
coro = sleeper()
try:
    coro.throw(StopIteration(3))
except StopIteration as e:
    print('unstarted throw', e.value)
async def cancellable():
    try:
        await asyncio.sleep(10)
    finally:
        raise StopIteration(4)
async def main():
    task = asyncio.create_task(cancellable())
    await asyncio.sleep(0)
    task.cancel()
    try:
        await task
    except RuntimeError as e:
        print('cancel', e)
asyncio.run(main())
""",
    # PEP 479 for async generators: StopIteration and
    # StopAsyncIteration (subclasses included) escaping the
    # body, athrow into a started one, aclose through a
    # finally, and athrow on just-started/finished ones
    """
import asyncio
class MyStop(StopIteration):
    pass
class MyAsyncStop(StopAsyncIteration):
    pass
async def agen(exc):
    yield 1
    raise exc
async def main():
    for exc in (StopIteration(2), StopAsyncIteration(2),
                MyStop(2), MyAsyncStop(2)):
        it = agen(exc)
        print(await it.__anext__())
        try:
            await it.__anext__()
        except RuntimeError as e:
            print(e, type(e.__cause__).__name__)
    async def two():
        yield 1
        yield 2
    it = two()
    print(await it.__anext__())
    try:
        await it.athrow(StopAsyncIteration(8))
    except RuntimeError as e:
        print('athrow', e)
    async def closing():
        try:
            yield 1
        finally:
            raise MyStop(6)
    it = closing()
    print(await it.__anext__())
    try:
        await it.aclose()
    except RuntimeError as e:
        print('aclose', e, type(e.__cause__).__name__)
    it = two()
    print('unstarted athrow', await it.athrow(StopIteration(5)))
    it = two()
    try:
        await it.athrow(StopAsyncIteration(6))
    except StopAsyncIteration as e:
        print('unstarted athrow async', e.args)
    it = agen(StopIteration(1))
    print(await it.__anext__())
    try:
        await it.__anext__()
    except RuntimeError:
        print('finished athrow', await it.athrow(ValueError(7)))
asyncio.run(main())
""",
    # PEP 479 in async generator expressions and through an
    # async generator awaiting a coroutine; a coroutine
    # raising StopAsyncIteration still raises it raw
    """
import asyncio
def helper():
    raise StopIteration(2)
async def inner():
    raise StopIteration(9)
async def main():
    async def src():
        yield 1
    try:
        print([x async for x in (helper() async for _ in src())])
    except RuntimeError as e:
        print('async genexp', e)
    async def agen():
        yield 1
        await inner()
        yield 2
    it = agen()
    print(await it.__anext__())
    try:
        await it.__anext__()
    except RuntimeError as e:
        print('agen await', e)
    async def raw():
        raise StopAsyncIteration(1)
    try:
        await raw()
    except StopAsyncIteration as e:
        print('coro raw', e.args)
asyncio.run(main())
""",
    # async generator finalizer: dropping an iterated async
    # generator (or breaking out of async for) schedules its
    # aclose() on the loop, and one still held when
    # asyncio.run ends is closed by shutdown_asyncgens()
    """
import asyncio, gc
log = []
async def agen(tag):
    try:
        yield 1
        yield 2
    finally:
        log.append(tag + "-start")
        await asyncio.sleep(0)
        log.append(tag + "-done")
async def main():
    a = agen("a")
    print(await anext(a))
    del a
    gc.collect()
    await asyncio.sleep(0.05)
    print(log)
    async for x in agen("b"):
        print(x)
        break
    await asyncio.sleep(0.05)
    print(log)
    c = agen("c")
    print(await anext(c))
    return c
c = asyncio.run(main())
print("held", log)
""",
    # sys.set_asyncgen_hooks: firstiter fires on the first
    # __anext__/aclose call, finalizer replaces the default
    # aclose, a never-iterated or finished generator is not
    # finalized, and setting only firstiter keeps the default
    # finalizer
    """
import asyncio, gc, sys
log = []
seen = []
async def agen(tag):
    try:
        yield 1
        yield 2
    finally:
        log.append(tag)
async def main():
    sys.set_asyncgen_hooks(
        firstiter=lambda g: seen.append("first"),
        finalizer=lambda g: seen.append("final"))
    a = agen("a")
    print(await anext(a), seen)
    del a
    gc.collect()
    await asyncio.sleep(0.05)
    print(seen, log)
    b = agen("b")
    del b
    gc.collect()
    await asyncio.sleep(0.05)
    print("never iterated", seen, log)
    c = agen("c")
    await c.aclose()
    del c
    gc.collect()
    await asyncio.sleep(0.05)
    print("aclose first", seen, log)
    sys.set_asyncgen_hooks(firstiter=lambda g: seen.append("f2"),
                           finalizer=None)
    d = agen("d")
    print(await anext(d))
    del d
    gc.collect()
    await asyncio.sleep(0.05)
    print("only firstiter", seen, log)
    sys.set_asyncgen_hooks(firstiter=None, finalizer=None)
asyncio.run(main())
""",
    # aiter()/anext() builtins, with default and error messages
    """
import asyncio
async def agen():
    yield 1
    yield 2
class AI:
    def __aiter__(self):
        return self
    async def __anext__(self):
        raise StopAsyncIteration
async def main():
    it = aiter(agen())
    print(await anext(it), await anext(it), await anext(it, 99))
    print(await anext(AI(), "done"))
    try:
        await anext(AI())
    except StopAsyncIteration:
        print("stop")
    for bad in (3, iter([1])):
        try:
            aiter(bad)
        except TypeError as e:
            print(e)
        try:
            anext(bad)
        except TypeError as e:
            print(e)
asyncio.run(main())
""",
    # an async generator step while another is running, and
    # reusing a finished step/coroutine, raise RuntimeError
    # like CPython
    """
import asyncio
async def agen():
    await asyncio.sleep(0.05)
    yield 1
    yield 2
async def coro():
    return 3
async def main():
    b = agen()
    task = asyncio.create_task(b.__anext__())
    await asyncio.sleep(0.01)
    for make in (lambda: b.__anext__(), lambda: b.aclose(),
                 lambda: b.asend(None),
                 lambda: b.athrow(ValueError)):
        try:
            await make()
        except RuntimeError as e:
            print(e)
    print(await task)
    step = b.aclose()
    print(await step)
    try:
        await step
    except RuntimeError as e:
        print(e)
    co = coro()
    print(await co)
    try:
        await co
    except RuntimeError as e:
        print(e)
    co = coro()
    co.close()
    try:
        await co
    except RuntimeError as e:
        print(e)
    co = coro()
    try:
        co.send(1)
    except TypeError as e:
        print(e)
    co.close()
asyncio.run(main())
""",
    # __del__ runs on refcount drop (and gc for cycles), is
    # inherited, and a temporary is freed after its statement
    """
import gc
log = []
class C:
    def __init__(self, n):
        self.n = n
    def __del__(self):
        log.append(self.n)
c = C("a")
print(c.n)
del c
print(log)
class D(C):
    pass
d = D("b")
del d
print(log)
x = C("cycle")
x.self = x
del x
print(log)
gc.collect()
print(log)
def make():
    C("temp")
    print(log)
make()
print(log)
""",
    # finalizer with no running loop drives aclose()
    # synchronously; closing an unstarted step and asend()
    # with a value on an unstarted generator leave it usable
    """
import asyncio, gc
log = []
async def agen():
    try:
        yield 1
        yield 2
    finally:
        log.append("fin")
b = agen()
step = b.__anext__()
try:
    step.send(None)
except StopIteration as e:
    print(e.value)
del b, step
gc.collect()
print(log)
async def main():
    a = agen()
    step = a.__anext__()
    step.close()
    print(await anext(a))
    await a.aclose()
    c = agen()
    try:
        await c.asend(5)
    except TypeError as e:
        print(e)
    print(await anext(c))
    await c.aclose()
asyncio.run(main())
print(log)
""",
    # exception chaining: __context__ from except/finally/with,
    # implicit errors, interpreted exceptions, VM functions
    """
class MyErr(Exception):
    pass
class Other(Exception):
    pass
try:
    try:
        raise MyErr("m")
    except MyErr:
        raise Other("o")
except Other as e:
    print(type(e.__context__).__name__, e.__cause__,
          e.__suppress_context__)
def boom():
    raise TypeError("t")
try:
    try:
        raise ValueError("v")
    except ValueError:
        boom()
except TypeError as e:
    print(type(e.__context__).__name__)
def vm_implicit():
    try:
        raise ValueError("v")
    except ValueError:
        x = 1 // 0
try:
    vm_implicit()
except ZeroDivisionError as e:
    print(type(e.__context__).__name__)
try:
    try:
        raise ValueError("v")
    finally:
        raise KeyError("k")
except KeyError as e:
    print(type(e.__context__).__name__)
class CM:
    def __enter__(self):
        return self
    def __exit__(self, t, v, tb):
        print("exit", t.__name__)
        raise TypeError("t")
try:
    with CM():
        raise MyErr("m")
except TypeError as e:
    print(type(e.__context__).__name__)
try:
    try:
        raise ValueError("v")
    except ValueError:
        try:
            raise KeyError("k")
        except KeyError:
            raise TypeError("t")
except TypeError as e:
    print(type(e.__context__).__name__,
          type(e.__context__.__context__).__name__)
""",
    # raise ... from / from None / from class, manual chain
    # assignment with validation, invalid raise operands
    """
try:
    try:
        raise ValueError("v")
    except ValueError as ve:
        raise KeyError("k") from ve
except KeyError as e:
    print(type(e.__context__).__name__,
          type(e.__cause__).__name__, e.__suppress_context__)
try:
    try:
        raise ValueError("v")
    except ValueError:
        raise KeyError("k") from None
except KeyError as e:
    print(type(e.__context__).__name__, e.__cause__,
          e.__suppress_context__)
try:
    raise ValueError("v") from KeyError
except ValueError as e:
    print(type(e.__cause__).__name__, e.__cause__.args)
class MyErr(Exception):
    pass
e = MyErr("m")
e.__cause__ = ValueError("v")
print(type(e.__cause__).__name__, e.__suppress_context__)
try:
    e.__cause__ = 42
except TypeError as ex:
    print(ex)
try:
    e.__context__ = 42
except TypeError as ex:
    print(ex)
try:
    raise ValueError("v") from 42
except TypeError as ex:
    print(ex)
try:
    raise 42
except TypeError as ex:
    print(ex)
class Foo:
    pass
try:
    raise Foo()
except TypeError as ex:
    print(ex)
print(ValueError("x").__traceback__)
try:
    raise ValueError("x")
except ValueError as ex:
    print(ex.__traceback__ is not None)
""",
    # sys.exception()/exc_info(), re-raising a stored instance,
    # errors while matching a handler type
    """
import sys
print(sys.exception(), sys.exc_info())
try:
    raise ValueError("v")
except ValueError:
    print(type(sys.exception()).__name__,
          sys.exc_info()[0].__name__, sys.exc_info()[1])
    def check():
        print(type(sys.exception()).__name__)
    check()
print(sys.exception())
e1 = ValueError("e1")
try:
    raise KeyError("k")
except KeyError:
    try:
        raise e1
    except ValueError as e:
        print(type(e.__context__).__name__)
try:
    raise e1
except ValueError as e:
    print(type(e.__context__).__name__)
try:
    try:
        raise ValueError("v")
    except UndefinedName:
        pass
except NameError as e:
    print(type(e.__context__).__name__)
def vm_handler_type():
    try:
        raise ValueError("v")
    except UndefinedName:
        pass
try:
    vm_handler_type()
except NameError as e:
    print(type(e.__context__).__name__)
""",
    # generators inherit the resumer's handled exception, keep
    # their own while parked in an except, throw/close chain
    """
import sys
def gen():
    yield 1
    raise TypeError("t")
g = gen()
next(g)
try:
    raise ValueError("v")
except ValueError:
    try:
        next(g)
    except TypeError as e:
        print(type(e.__context__).__name__)
def own():
    try:
        raise KeyError("k")
    except KeyError:
        yield 1
        raise TypeError("t")
g = own()
next(g)
try:
    raise ValueError("v")
except ValueError:
    print("caller still handling")
    try:
        next(g)
    except TypeError as e:
        print(type(e.__context__).__name__)
def check():
    print(type(sys.exception()).__name__
          if sys.exception() else None)
    yield 1
try:
    raise ValueError("v")
except ValueError:
    next(check())
def fin():
    try:
        yield 1
    finally:
        raise KeyError("k")
g = fin()
next(g)
try:
    g.close()
except KeyError as e:
    print(type(e.__context__).__name__)
g = fin()
next(g)
try:
    g.throw(ValueError("v"))
except KeyError as e:
    print(type(e.__context__).__name__)
""",
    # async chaining: awaited coroutine and task exceptions
    # chain from the awaiting handler
    """
import asyncio
async def boom():
    raise TypeError("t")
async def main():
    try:
        try:
            raise ValueError("v")
        except ValueError:
            await boom()
    except TypeError as e:
        print(type(e.__context__).__name__)
    try:
        raise ValueError("v")
    except ValueError:
        task = asyncio.create_task(boom())
        try:
            await task
        except TypeError as e:
            print(type(e.__context__).__name__)
    try:
        raise ValueError("v")
    except ValueError:
        coro = boom()
    try:
        await coro
    except TypeError as e:
        print(type(e.__context__).__name__ if e.__context__
              else None)
asyncio.run(main())
""",
    # next() propagates a StopIteration subclass with its real
    # type; iteration and yield from still end on it
    """
class Done(StopIteration):
    pass
class It:
    def __iter__(self):
        return self
    def __next__(self):
        raise Done(42)
try:
    next(It())
except StopIteration as e:
    print(type(e).__name__, e.value, e.args)
print(next(It(), "dflt"), list(It()))
for x in It():
    print("x", x)
print("for done")
def deleg():
    result = yield from It()
    yield result
print(list(deleg()))
try:
    raise ValueError("v")
except ValueError:
    try:
        next(It())
    except Done as e:
        print(type(e.__context__).__name__)
""",
    # exception groups and except* (PEP 654): each handler
    # splits the remaining group, nesting preserved, the
    # unhandled remainder is re-raised
    """
inner = ExceptionGroup("inner", [ValueError(1), TypeError(2)])
try:
    try:
        raise ExceptionGroup("outer", [inner, ValueError(3),
                                       KeyError(4)])
    except* ValueError as e:
        print("V", e.message, e.exceptions)
    except* TypeError as e:
        print("T", e.message, e.exceptions)
except BaseExceptionGroup as e:
    print("remainder", e.message, e.exceptions)
""",
    # a non-group exception is wrapped, subclass and tuple
    # handlers match, else/finally and handler-name deletion
    # behave like a plain except
    """
class MyErr(ValueError):
    pass
try:
    raise MyErr(1)
except* (TypeError, ValueError) as e:
    print(type(e).__name__, repr(e.message), e.exceptions)
else:
    print("else")
finally:
    print("finally")
try:
    print(e)
except NameError:
    print("name deleted")
try:
    try:
        raise ValueError(2)
    except* TypeError:
        print("no")
except ValueError as e:
    print("plain reraised", e)
""",
    # exceptions raised in handlers are collected with the
    # remainder into a group with an empty message; a single
    # one propagates plain; a bare raise merges its subgroup
    # back into the remainder
    """
try:
    try:
        raise ExceptionGroup("g", [ValueError(1), TypeError(2),
                                   KeyError(3)])
    except* ValueError:
        raise RuntimeError("r1")
    except* TypeError:
        raise OSError("o1")
except BaseExceptionGroup as e:
    print(repr(e.message), e.exceptions)
try:
    try:
        raise ExceptionGroup("g", [ValueError(1)])
    except* ValueError:
        raise RuntimeError("only")
except RuntimeError as e:
    print("single plain", e, type(e.__context__).__name__)
try:
    try:
        raise ExceptionGroup("g", [ValueError(1), TypeError(2)])
    except* ValueError:
        raise
    except* TypeError:
        print("T handled")
except BaseExceptionGroup as e:
    print("bare merged", e.message, e.exceptions)
""",
    # group attributes and methods, BaseExceptionGroup with a
    # KeyboardInterrupt, validation errors, isinstance checks
    """
g = ExceptionGroup("msg", [ValueError(1),
                           ExceptionGroup("sub", [TypeError(2)])])
print(g.message, g.exceptions, g.args)
print(str(g), repr(g))
print(g.subgroup(ValueError), g.split(ValueError))
print(g.derive([KeyError(3)]),
      g.subgroup(lambda e: isinstance(e, TypeError)))
beg = BaseExceptionGroup("b", [KeyboardInterrupt(), ValueError(1)])
print(type(beg).__name__, beg.split(Exception))
print(type(BaseExceptionGroup("x", [ValueError(1)])).__name__)
print(isinstance(g, Exception), isinstance(g, BaseExceptionGroup),
      issubclass(ExceptionGroup, BaseExceptionGroup),
      issubclass(BaseExceptionGroup, Exception))
for make in (lambda: ExceptionGroup("x", []),
             lambda: ExceptionGroup("x", [KeyboardInterrupt()]),
             lambda: ExceptionGroup(1, [ValueError()]),
             lambda: ExceptionGroup("x", [1])):
    try:
        make()
    except Exception as e:
        print(type(e).__name__, e)
""",
    # interpreted exceptions inside groups, a group subclass,
    # plain except catching the whole group, and the TypeErrors
    # for catching a group type (or a non-exception) with except*
    """
class MyErr(ValueError):
    pass
class MyGroup(ExceptionGroup):
    pass
g = MyGroup("m", [MyErr(1), TypeError(2)])
print(type(g).__name__, repr(g))
try:
    raise g
except* ValueError as e:
    print("V", e.exceptions)
except* TypeError as e:
    print("T", e.exceptions)
try:
    raise ExceptionGroup("g", [ValueError(1)])
except ExceptionGroup as e:
    print("whole group", e.exceptions)
for cond in (ExceptionGroup, 42):
    try:
        try:
            raise ExceptionGroup("g", [ValueError(1)])
        except* cond:
            print("no")
    except TypeError as e:
        print("te", e, type(e.__context__).__name__)
""",
    # except* inside a function, a generator (yield in the
    # handler) and an async function (await in the handler);
    # sys.exception() is the matched subgroup
    """
import sys
def f(n):
    try:
        raise ExceptionGroup("g", [ValueError(n), TypeError(n + 1)])
    except* ValueError as e:
        print("V", e.exceptions, sys.exception() is e)
    except* TypeError as e:
        print("T", e.exceptions)
    return "ret"
print(f(1))
def gen():
    try:
        raise ExceptionGroup("g", [ValueError(1)])
    except* ValueError:
        yield "from handler"
print(list(gen()))
import asyncio
async def main():
    try:
        raise ExceptionGroup("g", [ValueError(1), TypeError(2)])
    except* ValueError:
        await asyncio.sleep(0)
        print("awaited")
    except* TypeError:
        print("T")
asyncio.run(main())
""",
    # chaining: the matched subgroup and the remainder keep
    # the original cause; a handler-raised exception chains
    # from its matched subgroup; handler types are evaluated
    # in order, interleaved with the handlers
    """
try:
    try:
        raise ExceptionGroup("g", [ValueError(1), TypeError(2)]) \
            from RuntimeError("cause")
    except* ValueError as e:
        print("matched cause", e.__cause__)
except BaseExceptionGroup as e:
    print("remainder cause", e.__cause__, e.exceptions)
def make(n, exc_type):
    print("eval", n)
    return exc_type
try:
    raise ExceptionGroup("g", [ValueError(1), TypeError(2)])
except* make(1, ValueError):
    print("V handler")
except* make(2, TypeError):
    print("T handler")
""",
    # except* on the bytecode VM: dispatch inside a function
    # splits, collects handler-raised exceptions, runs the
    # finally once at the end; sys.exception() is the subgroup
    """
import sys
def f(n):
    try:
        raise ExceptionGroup("g", [ValueError(n), TypeError(n + 1),
                                   KeyError(n + 2)])
    except* ValueError as e:
        print("V", e.exceptions, sys.exception() is e)
        raise RuntimeError("r")
    except* TypeError as e:
        print("T", e.exceptions)
    finally:
        print("fin")
    return "ret"
try:
    print(f(1))
except BaseExceptionGroup as e:
    print("outer", repr(e.message), e.exceptions)
def g():
    try:
        raise ValueError(9)
    except* TypeError:
        print("no")
    else:
        print("else")
    finally:
        print("fin2")
try:
    g()
except ValueError as e:
    print("plain", e)
def h():
    try:
        raise ExceptionGroup("g", [ValueError(1), TypeError(2)])
    except* ValueError:
        raise
    except* TypeError:
        print("T handled")
try:
    h()
except BaseExceptionGroup as e:
    print("bare", e.message, e.exceptions)
""",
    # except* handler names declared global/nonlocal/cell are
    # bound and deleted in that namespace on the VM too
    """
ge = "before"
def use_global():
    global ge
    try:
        raise ExceptionGroup("g", [ValueError(1)])
    except* ValueError as ge:
        print("global in", ge.exceptions)
    try:
        print("global after", ge)
    except NameError:
        print("global deleted")
use_global()
try:
    print("module ge", ge)
except NameError:
    print("module ge deleted")
def outer():
    e = "outer-before"
    def inner():
        nonlocal e
        try:
            raise ExceptionGroup("g", [TypeError(2)])
        except* TypeError as e:
            print("nonlocal in", e.exceptions)
        try:
            print("nonlocal after", e)
        except NameError:
            print("nonlocal deleted")
    inner()
    try:
        print("outer e", e)
    except NameError:
        print("outer e deleted")
outer()
def cell_case():
    fns = []
    try:
        raise ExceptionGroup("g", [ValueError(3)])
    except* ValueError as e:
        fns.append(lambda: e)
        print("cell in", fns[0]().exceptions)
    try:
        print(fns[0]())
    except NameError:
        print("cell deleted")
cell_case()
""",
    # nested except*, a loop with break and a with block raising
    # inside an except* handler, all on the VM
    """
def nested():
    try:
        raise ExceptionGroup("g", [ValueError(1), TypeError(2)])
    except* ValueError:
        for i in range(5):
            if i == 2:
                break
            print("loop", i)
        try:
            raise ExceptionGroup("h", [KeyError(3), OSError(4)])
        except* KeyError as e:
            print("nested K", e.exceptions)
            raise RuntimeError("from nested")
    except* TypeError:
        print("T")
try:
    nested()
except BaseExceptionGroup as e:
    print("nested outer", repr(e.message), e.exceptions)
class CM:
    def __enter__(self):
        return self
    def __exit__(self, *args):
        print("exit", args[0].__name__ if args[0] else None)
        return False
def with_case():
    try:
        raise ExceptionGroup("g", [ValueError(1), TypeError(2)])
    except* ValueError:
        with CM():
            raise KeyError(9)
    except* TypeError:
        print("T2")
try:
    with_case()
except BaseException as e:
    print("with outer", type(e).__name__,
          getattr(e, "exceptions", e))
""",
    # handler types evaluated interleaved on the VM (even once
    # nothing remains), sys.exception() while evaluating, and
    # the validation / bad-name errors propagating plain
    """
import sys
def make(n, exc_type):
    print("eval", n, type(sys.exception()).__name__,
          getattr(sys.exception(), "exceptions", sys.exception()))
    return exc_type
def eval_case():
    try:
        raise ExceptionGroup("g", [ValueError(1)])
    except* make(1, ValueError):
        print("V")
    except* make(2, TypeError):
        print("T")
    except* make(3, KeyError):
        print("K")
eval_case()
def bad_type():
    try:
        raise ExceptionGroup("g", [ValueError(1)])
    except* ExceptionGroup:
        print("no")
try:
    bad_type()
except TypeError as e:
    print("bad type", e, type(e.__context__).__name__)
def bad_eval():
    try:
        raise ExceptionGroup("g", [ValueError(1), TypeError(2)])
    except* ValueError:
        print("V handled")
    except* undefined_name:
        print("no")
try:
    bad_eval()
except NameError as e:
    print("bad eval", type(e.__context__).__name__,
          e.__context__.exceptions)
""",
    # yield/await inside except* handlers on the VM: throw and
    # close into a handler collect like CPython, an async
    # handler raising after an await is collected too
    """
def gen():
    try:
        raise ExceptionGroup("g", [ValueError(1), TypeError(2)])
    except* ValueError:
        yield "in V"
        print("after yield")
    except* TypeError:
        print("T handler")
    print("gen end")
g = gen()
print(next(g))
try:
    g.throw(RuntimeError("thrown"))
except BaseException as e:
    print("throw out", type(e).__name__,
          getattr(e, "exceptions", e))
g = gen()
print(next(g))
g.close()
print("closed")
import asyncio
async def amain():
    try:
        raise ExceptionGroup("g", [ValueError(1), TypeError(2),
                                   KeyError(3)])
    except* ValueError:
        await asyncio.sleep(0)
        raise RuntimeError("async r")
    except* TypeError:
        await asyncio.sleep(0)
        print("async T")
    print("async end")
try:
    asyncio.run(amain())
except BaseExceptionGroup as e:
    print("async outer", e.exceptions)
""",
    # except* repeated in a loop and under recursion on the VM,
    # the finally seeing the combined remainder, and a
    # handler-raised exception chaining from its subgroup
    """
import sys
def loop_case():
    for n in range(3):
        try:
            raise ExceptionGroup("g", [ValueError(n)])
        except* ValueError as e:
            print("iter", e.exceptions)
loop_case()
def rec(n):
    try:
        if n:
            rec(n - 1)
        raise ExceptionGroup("g", [ValueError(n)])
    except* ValueError as e:
        print("rec", n, e.exceptions)
rec(2)
def fin_case():
    try:
        try:
            raise ExceptionGroup("g", [ValueError(1),
                                       TypeError(2)])
        except* ValueError:
            print("V")
    finally:
        print("fin sys", type(sys.exception()).__name__,
              sys.exception().exceptions)
try:
    fin_case()
except BaseExceptionGroup as e:
    print("fin outer", e.exceptions)
def chain_case():
    try:
        raise ExceptionGroup("g", [ValueError(1)])
    except* ValueError as e:
        raise RuntimeError("r")
try:
    chain_case()
except RuntimeError as e:
    print("chain", type(e.__context__).__name__,
          e.__context__.exceptions)
""",
    # f-string debug "=" (repr by default, the expression text
    # as written), conversions/specs after it, strings with
    # braces/colons inside a field
    """
x = "hi"
w = 6
def f(a=0):
    return a
print(f"{x=}|{x = }|{ x=}|{x=!r}|{x=:>6}|{x=:}|{x==x}")
print(f"{f(a=1)=}|{'a:b'} {'a!r'} {'}'}")
print(f"{ {'a': 1}= }|{x=:{w}}")
""",
    # trailing-dot floats and starred for/comprehension targets
    """
print(5., .5, 5.e2, 5.j, 1 .real, 5..real)
for a, *b in [(1, 2, 3), (4,)]:
    print(a, b)
for *a, b in [(1, 2, 3)]:
    print(a, b)
print([(a, b) for a, *b in [(1, 2, 3)]])
def f():
    out = []
    for a, *b in [(1, 2, 3)]:
        out.append((a, b))
    return out, [x for *x, y in [(1, 2, 3)]]
print(f())
""",
    # "in" through __iter__ / the __getitem__ sequence
    # protocol, element __eq__ honoured in containers, and
    # identity counting as equal (nan)
    """
class C:
    def __init__(self, v):
        self.v = v
    def __eq__(self, other):
        return isinstance(other, C) and self.v == other.v
    def __hash__(self):
        return hash(self.v)
class ByIter:
    def __iter__(self):
        return iter([C(1), C(2)])
class ByGetitem:
    def __getitem__(self, i):
        if i >= 2:
            raise IndexError
        return C(i + 10)
print(C(2) in ByIter(), C(3) in ByIter())
print(C(11) in ByGetitem(), C(99) in ByGetitem())
print(C(1) in [C(1)], C(1) in (C(1),), C(1) in {C(1)},
      C(1) in {C(1): "x"}, C(2) not in [C(1)])
nan = float("nan")
print(nan in [nan], nan == nan)
for make in (lambda: 1 in 2, lambda: [] in {}):
    try:
        make()
    except TypeError as e:
        print("te", e)
""",
    # recursive containers repr with CPython's placeholders;
    # siblings are not placeholders
    """
x = []
x.append(x)
print(x, repr(x))
d = {}
d["s"] = d
print(d)
t = ([],)
t[0].append(t)
print(t)
y = [1]
print([y, y], frozenset(), frozenset([1]))
class R:
    def __repr__(self):
        return "R(" + repr(self.x) + ")"
r = R()
r.x = [r]
print(r)
""",
    # globals()/locals()/vars()/dir() and eval/exec seeing
    # the caller's scope by default
    """
x = 10
print(globals()["x"], locals() is globals())
globals()["y"] = 20
print(y)
def f(a):
    b = a + 1
    print(sorted(locals()), locals()["b"], globals()["x"],
          sorted(vars()), dir())
    return eval("x + b"), sorted(eval("locals()"))
print(f(1))
class C:
    v = 1
    print("class", locals().get("v"), globals()["x"])
exec("z = x + 5")
print(z, eval("x + 1"))
""",
    # reflected comparisons, container equality/ordering
    # with interpreted __eq__/__lt__, set subset comparisons
    """
class A:
    def __init__(self, v):
        self.v = v
    def __eq__(self, other):
        return isinstance(other, A) and self.v == other.v
    def __lt__(self, other):
        return self.v < other.v
    def __hash__(self):
        return hash(self.v)
class B:
    def __eq__(self, other):
        return NotImplemented
print(1 == A(1), B() == A(1), A(1) in [B()])
print([A(1)] == [A(1)], (A(1),) == (A(1),),
      {A(1): 2} == {A(1): 2}, {A(1)} == {A(1)})
print([A(1), A(2)] < [A(1), A(3)], [1] < [1, 0],
      {1, 2} < {1, 2, 3}, {1, 2} <= {1, 2}, {1, 2} > {1})
class Plain:
    pass
try:
    print(Plain() < 1)
except TypeError as e:
    print("te", e)
""",
    # reversed() over the __len__/__getitem__ sequence
    # protocol (bounded by the length), and not-reversible
    # errors for __iter__-only objects
    """
class Seq:
    def __len__(self):
        return 3
    def __getitem__(self, i):
        return i * 10
print(list(reversed(Seq())))
class IterOnly:
    def __iter__(self):
        return iter([1, 2])
try:
    print(list(reversed(IterOnly())))
except TypeError as e:
    print("te", e)
""",
    # locals() shows free variables and the __class__ cell;
    # a genexp's locals are ".0", its targets and free vars
    """
def outer():
    count = 0
    def inc():
        nonlocal count
        count += 1
        return count, sorted(locals())
    print(inc())
    print(sorted(locals()), locals()["count"])
outer()
class C:
    def m(self):
        print(sorted(locals()))
        return super()
C().m()
def f():
    y = 1
    print(list((y, sorted(locals())) for i in range(1)))
    def gen():
        n = 5
        yield sorted(locals())
    print(list(gen()))
f()
""",
    # PEP 695 type parameters and type aliases (v0.26.0)
    "type Alias = int\n"
    "print(Alias, Alias.__value__, Alias.__name__, Alias.__module__, "
    "Alias.__type_params__)",
    "type L[T] = list[T]\n"
    "print(L, L.__value__, L[int], L[int].__origin__, L[int].__args__, "
    "L.__type_params__)",
    "type Rec = list[Rec]\nprint(Rec.__value__)",
    "type Bad = UndefinedName\nprint(Bad)\n"
    "try:\n    print(Bad.__value__)\nexcept NameError as e:\n"
    "    print('NameError', e)",
    "def f[T: int, *Ts, **P](x: T, *a: *Ts, **k: P.kwargs) -> T:\n"
    "    return x\n"
    "print(f(3), f.__type_params__, f.__annotations__)\n"
    "print(f.__type_params__[0].__bound__, "
    "f.__type_params__[0].__constraints__)",
    "def cf[T: (int, str)](x: T) -> T:\n    return x\n"
    "print(cf.__type_params__[0].__constraints__, "
    "cf.__type_params__[0].__bound__)",
    "def g[T: UndefinedBound](x):\n    return x\n"
    "print(g.__type_params__)\n"
    "try:\n    print(g.__type_params__[0].__bound__)\n"
    "except NameError as e:\n    print('NameError', e)",
    "class C[T](list[T]):\n"
    "    def m(self, x: T) -> T:\n        return x\n"
    "    y: T\n"
    "print(C.__type_params__, C.__orig_bases__, C.__bases__, "
    "C.__annotations__)\n"
    "print(C[int], C[int].__args__, C().m(5), isinstance(C(), list))",
    "class C[T, *Ts, **P]:\n    pass\n"
    "print(C.__type_params__, C.__orig_bases__, C.__parameters__)",
    "class D[T]:\n    z = T\n"
    "class E[T]:\n    def m(self):\n        return T\n"
    "print(D.z, E().m())",
    "class Outer[T]:\n"
    "    def meth[U](self, x: U) -> U:\n        return x\n"
    "print(Outer.__type_params__, Outer.meth.__type_params__, "
    "Outer().meth(5))",
    "class C[T]:\n    pass\n"
    "class Sub(C[int]):\n    pass\n"
    "class Sub2[T](C[T]):\n    pass\n"
    "print(Sub.__type_params__, Sub.__orig_bases__, Sub.__bases__)\n"
    "print(Sub2.__type_params__, Sub2.__orig_bases__, Sub2.__bases__, "
    "Sub2[int])",
    "from typing import Generic, TypeVar\n"
    "T = TypeVar('T')\n"
    "class Old(Generic[T]):\n    pass\n"
    "class MyList(list[int]):\n    pass\n"
    "print(Old.__bases__, Old.__orig_bases__, Old.__type_params__, "
    "Old[int], Old.__parameters__)\n"
    "print(MyList.__bases__, MyList.__orig_bases__, "
    "isinstance(MyList(), list))",
    "def outer():\n"
    "    def inner[T](x: T) -> T:\n        return x\n"
    "    class Box[T]:\n"
    "        def get(self, x: T) -> T:\n            return x\n"
    "    type Local = list[int]\n"
    "    return inner(3), inner.__type_params__, Box[int], "
    "Box().get('a'), Local.__value__\n"
    "print(outer())",
    # function annotations are evaluated and stored (v0.26.0)
    "def pf(a: int, *args: str, b: float, **kw: bool) -> None:\n"
    "    pass\n"
    "print(pf.__annotations__, pf.__type_params__)",
    "log = []\n"
    "def mark(x):\n    log.append(x)\n    return int\n"
    "def dec(fn):\n    log.append('apply')\n    return fn\n"
    "@dec\n"
    "def g[T](x: mark('ann') = mark('default')) -> mark('ret'):\n"
    "    pass\n"
    "print(log)",
    "from __future__ import annotations\n"
    "def f[T](x: T, y: list[int]) -> T:\n    return x\n"
    "class C:\n    y: Undefined\n"
    "print(f.__annotations__, f.__type_params__, C.__annotations__)",
    "print(list[int], dict[str, int], set[str], tuple[int, ...], "
    "type[int])",
    "type Alias = int\n"
    "class C[T]:\n    pass\n"
    "for label, fn in [('alias-sub', lambda: Alias[int]), "
    "('too-many', lambda: C[int, str]), "
    "('call-alias', lambda: Alias(3)), "
    "('isinstance-alias', lambda: isinstance(1, Alias)), "
    "('isinstance-generic', lambda: isinstance(C(), C[int]))]:\n"
    "    try:\n        fn()\n"
    "    except TypeError as e:\n        print(label, e)\n"
    "print(type(C[int]()).__name__, C[int] == C[int])",
    "print(type(int))\ntype = 5\nprint(type)",
    # dict/set membership honours __hash__/__eq__ (v0.27.0)
    "class K:\n"
    "    def __init__(self, v):\n        self.v = v\n"
    "    def __hash__(self):\n        return hash(self.v)\n"
    "    def __eq__(self, o):\n"
    "        return isinstance(o, K) and self.v == o.v\n"
    "    def __repr__(self):\n        return f'K({self.v})'\n"
    "d = {K(1): 'a', K(2): 'b'}\n"
    "print(d.get(K(1)), d.pop(K(2)), d.setdefault(K(1), 'x'), list(d))\n"
    "d[K(1)] = 'z'\nd.update({K(1): 'w', K(3): 'c'})\n"
    "print(d, len(d), K(3) in d, dict.fromkeys([K(1), K(1)], 9))",
    "class K:\n"
    "    def __init__(self, v):\n        self.v = v\n"
    "    def __hash__(self):\n        return hash(self.v)\n"
    "    def __eq__(self, o):\n"
    "        return isinstance(o, K) and self.v == o.v\n"
    "    def __repr__(self):\n        return f'K({self.v})'\n"
    "print({K(1), K(1)}, sorted(x.v for x in {K(1), K(2)} | {K(2), K(3)}))\n"
    "print(sorted(x.v for x in {K(1), K(2)} - {K(1)}), "
    "sorted(x.v for x in {K(1), K(2)} & {K(2), K(3)}))\n"
    "s = {K(1)}\ns.add(K(1))\ns.discard(K(1))\n"
    "print(s, frozenset([K(1), K(1)]), "
    "hash(frozenset([K(1)])) == hash(frozenset([K(1)])))",
    "class K:\n"
    "    def __eq__(self, o):\n        return True\n"
    "print(K.__hash__)\n"
    "for label, fn in [('hash', lambda: hash(K())), "
    "('dict', lambda: {K(): 1}), ('set', lambda: {K()}), "
    "('in', lambda: K() in {})]:\n"
    "    try:\n        print(label, fn())\n"
    "    except TypeError as e:\n        print(label, 'TypeError', e)",
    "class A:\n"
    "    def __hash__(self):\n        return 1\n"
    "    def __eq__(self, o):\n        return True\n"
    "class B(A):\n    pass\n"
    "class C(A):\n"
    "    def __eq__(self, o):\n        return True\n"
    "class D(C):\n"
    "    def __hash__(self):\n        return 2\n"
    "print(hash(B()), B() == B(), hash(D()), {D(): 'x'}.get(D()))\n"
    "try:\n    print(hash(C()))\n"
    "except TypeError as e:\n    print('C', e)",
    "class K:\n"
    "    def __init__(self, v):\n        self.v = v\n"
    "    def __hash__(self):\n        return hash(self.v)\n"
    "    def __eq__(self, o):\n"
    "        return isinstance(o, K) and self.v == o.v\n"
    "    def __repr__(self):\n        return f'K({self.v})'\n"
    "def f():\n"
    "    d = {K(i % 2): i for i in range(4)}\n"
    "    return d, {K(i % 2) for i in range(4)}, d[K(1)]\n"
    "print(f())\n"
    "print({(K(1), 'a'): 9}.get((K(1), 'a')), "
    "hash((K(1),)) == hash((K(1),)))",
    "from dataclasses import dataclass\n"
    "@dataclass(frozen=True)\n"
    "class P:\n    x: int\n"
    "print({P(1): 'a'}.get(P(1)), len({P(1), P(1)}))\n"
    "@dataclass\n"
    "class Q:\n    x: int\n"
    "print(Q.__hash__)\n"
    "try:\n    print(hash(Q(1)))\n"
    "except TypeError as e:\n    print(e)\n"
    "@dataclass(frozen=True)\n"
    "class R:\n    x: int\n"
    "    def __eq__(self, o):\n"
    "        return isinstance(o, R) and self.x == o.x\n"
    "print({R(1): 'r'}.get(R(1)))",
    "class H:\n"
    "    def __hash__(self):\n        return 1\n"
    "    def __eq__(self, o):\n        return False\n"
    "h = H()\n"
    "print(h == h, h in {h}, {h: 1}[h], h in [h], [h].count(h))\n"
    "for v in [-1, -2, True, 2 ** 63, 2 ** 70]:\n"
    "    class V:\n"
    "        def __hash__(self, v=v):\n            return v\n"
    "    print(v, hash(V()))",
    "class R:\n"
    "    def __hash__(self):\n        return 1\n"
    "    def __eq__(self, o):\n        raise ValueError('eq boom')\n"
    "for label, fn in [('get', lambda: {R(): 1}.get(R())), "
    "('set', lambda: {R(), R()}), ('in', lambda: R() in {R()})]:\n"
    "    try:\n        print(label, fn())\n"
    "    except ValueError as e:\n        print(label, 'ValueError', e)\n"
    "class S:\n"
    "    def __hash__(self):\n        raise KeyError('h')\n"
    "try:\n    print({S(): 1})\n"
    "except KeyError as e:\n    print('KeyError', e)",
    "class T:\n"
    "    def __init__(self, v):\n        self.v = v\n"
    "    def __lt__(self, o):\n        return self.v < o.v\n"
    "    def __eq__(self, o):\n"
    "        return isinstance(o, T) and self.v == o.v\n"
    "    def __hash__(self):\n        return hash(self.v)\n"
    "    def __repr__(self):\n        return f'T({self.v})'\n"
    "xs = [T(2), T(1), T(2)]\n"
    "print(xs.count(T(2)), xs.index(T(1)), min(xs), max(xs))\n"
    "xs.remove(T(2))\nprint(xs)\n"
    "import collections\n"
    "c = collections.Counter([T(1), T(1), T(2)])\n"
    "print(c[T(1)], len(c))",
    "class K:\n"
    "    def __init__(self, v):\n        self.v = v\n"
    "    def __hash__(self):\n        return hash(self.v)\n"
    "    def __eq__(self, o):\n"
    "        return isinstance(o, K) and self.v == o.v\n"
    "s = {K(1), K(2)}\nt = s\ns |= {K(2), K(3)}\n"
    "print(sorted(x.v for x in t), t is s)\n"
    "d = {K(1): 1}\ne = d\nd |= {K(1): 2}\n"
    "print(list(e.values()), e is d)\n"
    "class A:\n"
    "    __eq__ = object.__eq__\n"
    "    __hash__ = object.__hash__\n"
    "a = A()\nprint(a == a, a == A(), {a: 1}[a])",
    # host-type subclassing: class MyInt(int) and friends carry
    # a real host value (v0.28)
    'class MyInt(int): pass\nclass MyStr(str): pass\nclass MyList(list): pass\nclass MyDict(dict): pass\nprint(MyInt(5), MyInt(5) + 1, type(MyInt(5) + 1), MyInt("10", 16))\nprint(repr(MyStr("hi")), MyStr("hi").upper(), MyStr("a") + "b", len(MyStr("hi")))\nl = MyList([1, 2]); l.append(3); l += [4]\nprint(l, type(l), len(l), l[0], list(l), l == [1, 2, 3, 4])\nd = MyDict(a=1); d["b"] = 2\nprint(d, d.get("a"), sorted(d), "a" in d, type(d))\nprint(MyInt(), MyStr(), MyList(), MyDict(), bool(MyInt(0)), bool(MyList()))\nprint(isinstance(MyInt(5), int), issubclass(MyInt, int), type(MyInt(5)))',
    'class MyFloat(float): pass\nclass MyTuple(tuple): pass\nclass MySet(set): pass\nclass MyBytes(bytes): pass\nclass MyFrozen(frozenset): pass\nclass MyComplex(complex): pass\nprint(MyFloat(1.5) + 1, MyFloat("2.5"), type(MyFloat(1)))\nprint(MyTuple([1, 2]), MyTuple([1]) + (2,), MyTuple([1, 2])[0])\ns = MySet([1, 2]); s.add(3)\nprint(sorted(s), s == {1, 2, 3}, s | {4} == {1, 2, 3, 4})\nprint(MyBytes(b"ab"), MyBytes(b"ab").upper(), len(MyBytes(b"ab")))\nprint(MyFrozen([1, 2]) == frozenset([1, 2]), hash(MyFrozen([1])) == hash(frozenset([1])))\nprint(MyComplex(1, 2) + 1, MyComplex(1, 2).real, MyComplex(1, 2).imag)',
    'class MyInt(int): pass\nclass MyList(list): pass\nclass MyStr(str): pass\nclass Doubled(MyInt):\n    def __new__(cls, v): return super().__new__(cls, v * 2)\nprint(Doubled(21), type(Doubled(21)))\nclass Tagged(MyInt):\n    def __new__(cls, v, tag):\n        o = super().__new__(cls, v); o.tag = tag; return o\nt = Tagged(7, "x"); print(t, t.tag, type(t))\nclass Upper(MyStr):\n    def __new__(cls, s): return super().__new__(cls, s.upper())\nprint(Upper("hi"))\nclass WithInit(MyList):\n    def __init__(self, *a):\n        super().__init__(*a); self.ready = True\nw = WithInit([1, 2]); print(w, w.ready)\nclass NoInit(MyList):\n    def __init__(self, *a): pass\nprint(NoInit([1, 2]))\nclass NewOnly(MyList):\n    def __new__(cls, *a): return super().__new__(cls)\nprint(NewOnly([1, 2]))\ntry:\n    MyInt(5, 6)\nexcept TypeError as e:\n    print("TypeError", e)',
    'class MyInt(int): pass\nclass MyStr(str): pass\nclass Loud(MyInt):\n    def __repr__(self): return "Loud(%d)" % int(self)\nprint(Loud(5), repr(Loud(5)), [Loud(5)])\nclass Shout(MyStr):\n    def __repr__(self): return "Shout!"\nprint(Shout("hi"), repr(Shout("hi")))\nclass Plus(MyInt):\n    def __add__(self, other): return "plus!"\nprint(Plus(1) + 2, 2 + Plus(1))\nclass NI(MyInt):\n    def __eq__(self, other): return NotImplemented\n    def __lt__(self, other): return NotImplemented\nprint(NI(5) == 5, NI(5) != 5, NI(5) < 6, sorted([NI(3), NI(1)]))\nclass EqInt(MyInt):\n    def __eq__(self, other): return True\nprint(EqInt(5) == 999, EqInt.__hash__)\ntry:\n    hash(EqInt(5))\nexcept TypeError as e:\n    print("TypeError", e)\nclass WithSuper(MyInt):\n    def __str__(self): return "super=" + super().__str__()\nprint(WithSuper(5))',
    'class MyInt(int): pass\nclass MyList(list): pass\nclass MyDict(dict): pass\nm = MyInt(5); m.x = 1\nprint(m.x, m.__dict__, m.real, m.numerator, m.denominator)\ntry:\n    m.real = 9\nexcept AttributeError as e:\n    print("AttributeError", e)\ntry:\n    class Bad(MyInt):\n        __slots__ = ("tag",)\nexcept TypeError as e:\n    print("TypeError", e)\nclass Slotted(MyList):\n    __slots__ = ("tag",)\ns = Slotted([3]); s.tag = "t"; print(s, s.tag)\ntry:\n    s.other = 1\nexcept AttributeError as e:\n    print("AttributeError", e)\nprint(MyDict.fromkeys(["x", "y"], 0), type(MyDict.fromkeys(["x"])))\nprint(MyInt.from_bytes(b"\\x01\\x00", "little"), type(MyInt.from_bytes(b"\\x01", "big")))\nl = MyList(); MyList.append(l, 7); print(l, MyList.append)\nprint(MyList([3, 1]).copy(), type(MyList([1]).copy()))',
    'class MyInt(int): pass\nclass MyStr(str): pass\nclass MyList(list): pass\nclass MyDict(dict): pass\nclass MySet(set): pass\nl = MyList([1]); alias = l; l += [2]; print(l, l is alias)\nst = MySet([1]); salias = st; st |= {2}; print(sorted(st), st is salias)\nd = MyDict(a=1); dalias = d; d |= {"b": 2}; print(d, d is dalias)\nn = MyInt(5); n += 1; print(n, type(n))\ntxt = MyStr("a"); txt += "b"; print(txt, type(txt))\nprint(MyList([1]) * 2, MyStr("ab") * 2, -MyInt(5), ~MyInt(5), MyInt(1) << 4)\nprint("%d-%s-%r" % (MyInt(5), MyStr("hi"), MyStr("hi")))\nprint("{} {:03d} {!r}".format(MyStr("x"), MyInt(7), MyInt(7)))\nprint(f"{MyInt(5):03d}", format(MyStr("hi"), ">5"), ",".join([MyStr("a"), MyStr("b")]))\nprint(MyStr(",").join(["x", "y"]), MyStr("a,b").split(","))',
    'class MyInt(int): pass\nclass MyStr(str): pass\nclass MyList(list): pass\nclass MyDict(dict): pass\nprint(2 in MyList([1, 2]), "a" in MyDict(a=1), "ell" in MyStr("hello"))\nprint(MyStr("ell") in "hello", MyInt(2) in [1, 2, 3])\na, b = MyList([1, 2]); print(a, b)\nprint([x * 2 for x in MyList([1, 2])], {**MyDict(a=1), "b": 2})\ndef f(a=0, b=0): return a, b\nprint(f(**MyDict(a=1, b=2)), f(*MyList([1, 2])))\nmatch MyInt(5):\n    case MyInt(x): print("matched", x)\nmatch MyList([1, 2]):\n    case MyList([a, b]): print("list", a, b)\nmatch MyDict(a=1):\n    case {"a": v}: print("dict", v)\nmatch MyList([1, 2]):\n    case [a, b]: print("seq", a, b)\nclass Default(MyDict):\n    def __missing__(self, key): return "missing:" + key\nprint(Default(a=1)["z"], Default(a=1)["a"])',
    'class MyInt(int): pass\nclass Sub(MyInt): pass\nprint(Sub(9), Sub(9) + 1, isinstance(Sub(9), MyInt), type(Sub(9)))\nclass Plain:\n    def greet(self): return "hi"\nclass Mix(MyInt, Plain): pass\nprint(Mix(9), Mix(9).greet(), [c.__name__ for c in Mix.__mro__])\nimport collections, decimal, datetime\nclass OD(collections.OrderedDict): pass\nprint(OD(a=1), type(OD(a=1)), list(OD(a=1, b=2)))\nclass Dec(decimal.Decimal): pass\nprint(Dec("1.5") + 1, type(Dec("1.5")), repr(Dec("1.5")))\nclass DT(datetime.datetime): pass\nprint(DT(2026, 1, 2, 3, 4), DT(2026, 1, 2).year, repr(DT(2026, 1, 2)))\nprint(collections.Counter(MyInt(1) for _ in range(3)))\nprint(collections.Counter([1, 1, 2]))',
    'class MyInt(int): pass\nclass MyStr(str): pass\nclass MyList(list): pass\nprint([10, 20][MyInt(1)], list(range(MyInt(3))), abs(MyInt(-5)), hex(MyInt(255)))\nprint([10, 20, 30][MyInt(0):MyInt(2)], chr(MyInt(65)), ord(MyStr("A")))\nprint(int(MyStr("4")), float(MyInt(3)), str(MyInt(5)), bool(MyStr("")))\nprint(sorted([MyInt(3), MyInt(1)]), sum([MyInt(1), MyInt(2)]), min(MyList([2, 1])))\nprint(hash(MyInt(5)) == hash(5), {MyInt(5): "x"}[5], 5 in {MyInt(5)})\nclass Idx:\n    def __index__(self): return 1\nprint([10, 20][Idx()], list(range(Idx())), int(Idx()))\ntry:\n    len(MyInt(5))\nexcept TypeError as e:\n    print("TypeError", e)\ntry:\n    hash(MyList([1]))\nexcept TypeError as e:\n    print("TypeError", e)\ntry:\n    MyInt(5) + "x"\nexcept TypeError as e:\n    print("TypeError", e)\ntry:\n    object.__new__(MyInt)\nexcept TypeError as e:\n    print("TypeError", e)',
    'class MyInt(int): pass\nclass MyList(list): pass\nclass MyDict(dict): pass\ndef work(n):\n    total = MyInt(0)\n    xs = MyList()\n    for i in range(n):\n        total += MyInt(i)\n        xs.append(total)\n    d = MyDict(total=total, xs=xs)\n    return d["total"], xs, [x * 2 for x in xs if x > MyInt(1)]\nprint(work(4))\ndef make():\n    class Local(MyInt):\n        def double(self): return self * 2\n    return Local(21).double()\nprint(make())',
    # json (implemented in Pyroboros itself; the host encoder
    # rejects interpreted host-type subclass instances)
    """
import json
class MyInt(int): pass
class MyStr(str): pass
class MyList(list): pass
class MyDict(dict): pass
class MyFloat(float): pass
print(json.dumps({"a": MyInt(3), "b": MyList([1, MyStr("x")]),
                  "c": MyDict(x=1), "d": MyFloat(1.5)}))
print(json.dumps({MyInt(2): "x", MyStr("k"): 1, MyFloat(1.5): 2,
                  True: 3, None: 4}))
print(json.dumps({"b": 1, "a": [1, 2]}, sort_keys=True, indent=2))
print(json.dumps([1e16, 0.1, -0.0, float("nan"), float("inf")]))
print(json.dumps({"é": "✓"}, ensure_ascii=False), json.dumps({"é": 1}))
""",
    """
import json
print(list(json.JSONEncoder(indent=2).iterencode(
    {"a": [1, 2], "b": {"c": 3}})))
print(list(json.JSONEncoder().iterencode(
    [1, "x", None, True, 1.5, [], {}])))
print(list(json.JSONEncoder(default=lambda o: [1, 2]).iterencode(
    [object()])))
print(repr(json.dumps({"a": (1, 2)}, indent="\t",
                      separators=(",", " = "))))
print(repr(json.dumps([], indent=2)), repr(json.dumps({}, indent=2)))
""",
    """
import json
class Point:
    def __init__(self, x): self.x = x
print(json.dumps(Point(5), default=lambda o: {"x": o.x}))
class E(json.JSONEncoder):
    def default(self, o):
        if isinstance(o, Point): return {"point": o.x}
        return super().default(o)
print(json.dumps([Point(1)], cls=E), E().encode(Point(2)))
print(json.dumps(Point(3), cls=E, default=lambda o: "arg"))
try:
    json.dumps(object(), cls=E)
except TypeError as e:
    print("TypeError", e)
class Callable:
    def __call__(self, o): return "called"
print(json.dumps(object(), default=Callable()))
""",
    """
import json
class L(list):
    def __iter__(self): return iter([9])
class D(dict):
    def items(self): return [("z", 9)]
    def keys(self): return ["q"]
print(json.dumps(L([1, 2])), json.dumps(D(a=1)))
from collections import OrderedDict, Counter, namedtuple
print(json.dumps(OrderedDict(b=1, a=2)), json.dumps(Counter("aab")))
P = namedtuple("P", "x y")
print(json.dumps(P(1, 2)), json.dumps({"t": (1, 2)}))
s = [1]
print(json.dumps([s, s]))
""",
    """
import json
for fn in [lambda: json.dumps(object()),
           lambda: json.dumps({(1,): 2}),
           lambda: json.dumps(float("nan"), allow_nan=False),
           lambda: json.dumps({"b": 1, 2: 2}, sort_keys=True),
           lambda: json.dumps({"a": 1}, bogus=1),
           lambda: json.JSONEncoder(1),
           lambda: json.dumps(object(), default=42)]:
    try:
        print(fn())
    except Exception as e:
        print(type(e).__name__, e)
x = []
x.append(x)
try:
    json.dumps(x)
except ValueError as e:
    print("ValueError", e)
try:
    json.dumps(x, check_circular=False)
except RecursionError as e:
    print("RecursionError", e)
print(json.dumps({(1,): 2, "a": 3}, skipkeys=True))
print(json.dumps({(1,): 2}, indent=2, skipkeys=True))
""",
    """
import json
print(json.loads('{"a": [1, 2.5, null, true]}'))
print(json.loads('{"a": 1}', object_hook=lambda d: ("hook", d)))
print(json.loads('[1, 2]', parse_int=lambda s: int(s) * 10))
from decimal import Decimal
print(json.loads('[1.5]', parse_float=Decimal))
print(json.loads('[NaN, Infinity]',
                 parse_constant=lambda c: c.upper()))
print(json.loads(b'[1]'), json.loads('[1]'.encode('utf-16')))
print(json.loads('{"a": 1, "a": 2}'))
print(json.JSONDecoder(strict=False).decode('"a\x01b"'))
print(json.JSONDecoder().raw_decode('[1] extra'))
""",
    """
import json
try:
    json.loads('{bad')
except json.JSONDecodeError as e:
    print(e.msg, e.pos, e.lineno, e.colno, str(e))
for fn in [lambda: json.loads(''), lambda: json.loads(123),
           lambda: json.loads('[1] x'),
           lambda: json.JSONDecoder().decode(b'[1]'),
           lambda: json.loads('{}', object_hook=42)]:
    try:
        print(fn())
    except Exception as e:
        print(type(e).__name__, e)
class D(json.JSONDecoder):
    def decode(self, s): return ("custom", s)
print(json.loads('[1]', cls=D), D().decode('[1]'))
d = json.JSONDecoder()
d.object_hook = lambda o: ("mutated", o)
print(d.decode('{"a": 1}'))
""",
    """
import json, io
f = io.StringIO()
json.dump({"a": [1, 2]}, f, indent=2)
print(repr(f.getvalue()))
print(json.load(io.StringIO('[1, 2]')))
class W:
    def __init__(self): self.parts = []
    def write(self, s): self.parts.append(s)
w = W()
try:
    json.dump({"a": [1, object()]}, w)
except TypeError as e:
    print("TypeError", e, w.parts)
class R:
    def read(self): return '{"x": [1]}'
print(json.load(R()))
for fn in [lambda: json.dump(object(), None),
           lambda: json.load(None)]:
    try:
        print(fn())
    except Exception as e:
        print(type(e).__name__, e)
""",
    """
import json
import json.decoder, json.encoder, json.scanner
print(json.decoder.JSONDecodeError is json.JSONDecodeError)
print(json.encoder.JSONEncoder is json.JSONEncoder)
print(json.JSONEncoder, json.JSONDecoder)
print(isinstance(json.JSONEncoder(), json.JSONEncoder))
print(json.scanner.make_scanner(json.JSONDecoder())('[1]', 0))
from json import dumps, loads
print(dumps({"a": 1}), loads('[2]'), json.__version__)
e = json.JSONEncoder(indent=2, sort_keys=True)
print(e.indent, e.sort_keys, e.item_separator, e.key_separator)
e.indent = 4
print(e.encode({"a": 1}))
""",
    """
import json
def work(n):
    class MyInt(int): pass
    rows = [{"n": MyInt(i), "sq": [MyInt(i * i)]} for i in range(n)]
    return json.dumps(rows, sort_keys=True)
print(work(3))
print(json.loads(work(2)))
class E(json.JSONEncoder):
    def iterencode(self, o, _one_shot=False):
        return iter(["custom"])
print(E().encode({"a": 1}), E().encode("hi"))
print(json.dumps({"a": 1}, cls=E))
""",
    # copy (implemented in Pyroboros itself; the host module
    # cannot see interpreted objects, so deepcopy died and a
    # shallow copy aliased the instance __dict__)
    """
import copy
class P:
    def __init__(self, x): self.x = x; self.lst = [x]
    def __repr__(self): return f"P({self.x},{self.lst})"
p = P(1)
q = copy.copy(p)
print(q, q is p, q.lst is p.lst)
q.x = 99
print(p.x, q.x)
r = copy.deepcopy(p)
print(r, r.lst is p.lst)
shared = [1]
d = copy.deepcopy({"a": shared, "b": shared})
print(d, d["a"] is d["b"], d["a"] is shared)
c = []
c.append(c)
cc = copy.deepcopy(c)
print(cc[0] is cc, cc is c)
class Node:
    def __init__(self, name): self.name = name; self.next = None
a = Node("a"); b = Node("b"); a.next = b; b.next = a
a2 = copy.deepcopy(a)
print(a2.next.name, a2.next.next is a2)
t = ([1], 2)
print(copy.copy(t) is t, copy.deepcopy(t), copy.deepcopy(t)[0] is t[0])
plain = (1, "x")
print(copy.deepcopy(plain) is plain)
for v in [1, "s", None, True, 1.5, b"x", range(3), Ellipsis]:
    print(type(v).__name__, copy.copy(v) is v, copy.deepcopy(v) is v)
print(copy.deepcopy({1, 2}), copy.copy(frozenset([1])) is not None)
fs = frozenset([1])
print(copy.copy(fs) is fs, copy.deepcopy(fs) is fs)
sl = slice(1, [2])
print(copy.copy(sl) is sl, copy.deepcopy(sl), copy.deepcopy(sl).stop is sl.stop)
""",
    """
import copy
class C:
    def __copy__(self): return "copied"
    def __deepcopy__(self, memo): return "deep"
print(copy.copy(C()), copy.deepcopy(C()))
class OnlyDeep:
    def __deepcopy__(self, memo): return "deep only"
print(type(copy.copy(OnlyDeep())).__name__, copy.deepcopy(OnlyDeep()))
class OnlyShallow:
    def __copy__(self): return "shallow only"
print(copy.copy(OnlyShallow()), type(copy.deepcopy(OnlyShallow())).__name__)
class Inst:
    pass
inst = Inst()
inst.__copy__ = lambda: "instance copy"
inst.__deepcopy__ = lambda memo: "instance deep"
print(type(copy.copy(inst)).__name__, copy.deepcopy(inst))
class Shared:
    def __deepcopy__(self, memo): return Shared()
s = Shared()
pair = copy.deepcopy([s, s])
print(pair[0] is pair[1])
memo = {}
x = [1]
y = copy.deepcopy(x, memo)
print(copy.deepcopy(x, memo) is y, len(memo), id(memo) in memo)
fake = ["fake"]
print(copy.deepcopy(x, {id(x): fake}) is fake)
for fn in [lambda: copy.copy(), lambda: copy.copy(1, 2),
           lambda: copy.deepcopy(1, 2, 3)]:
    try:
        print(fn())
    except Exception as e:
        print(type(e).__name__, e)
""",
    """
import copy
class G:
    def __init__(self): self.v = [1]
    def __getstate__(self): return {"v": self.v, "extra": 9}
    def __setstate__(self, state):
        self.v = state["v"]; self.extra = state["extra"]
g = copy.deepcopy(G())
print(g.v, g.extra)
class Slots:
    __slots__ = ("x", "y")
    def __init__(self): self.x = [1]
s = copy.deepcopy(Slots())
print(s.x, hasattr(s, "y"))
class Both:
    __slots__ = ("x", "__dict__")
    def __init__(self): self.x = [1]; self.z = [2]
both = copy.deepcopy(Both())
print(both.x, both.z)
from dataclasses import dataclass, field
@dataclass(frozen=True)
class Frozen:
    x: list
f = Frozen([1])
fc = copy.deepcopy(f)
print(fc, fc.x is f.x)
@dataclass(frozen=True, slots=True)
class FrozenSlots:
    x: list
    y: int = 3
fs = FrozenSlots([1])
print(fs.__getstate__())
fsc = copy.deepcopy(fs)
print(fsc, fsc.x is fs.x, copy.copy(fs))
@dataclass(slots=True)
class Slotted:
    x: int
    y: list = field(default_factory=list)
@dataclass(slots=True)
class SubSlotted(Slotted):
    z: int = 3
print(Slotted.__slots__ if hasattr(Slotted, "__slots__") else None,
      SubSlotted(1).__getstate__())
print(copy.deepcopy(SubSlotted(1)))
""",
    """
import copy
class MyList(list): pass
ml = MyList([1, [2]]); ml.tag = [3]
mlc = copy.copy(ml)
print(type(mlc).__name__, mlc, mlc.tag is ml.tag, mlc[1] is ml[1])
mld = copy.deepcopy(ml)
print(type(mld).__name__, mld, mld.tag is ml.tag, mld[1] is ml[1])
class MyDict(dict): pass
md = MyDict(a=[1]); md.tag = 2
print(copy.deepcopy(md), copy.deepcopy(md)["a"] is md["a"],
      copy.deepcopy(md).tag)
class MyInt(int): pass
mi = MyInt(5); mi.tag = [1]
print(copy.copy(mi), type(copy.copy(mi)).__name__,
      copy.deepcopy(mi).tag is mi.tag)
class MyStr(str): pass
print(copy.deepcopy(MyStr("hi")), type(copy.deepcopy(MyStr("hi"))).__name__)
class MySet(set): pass
ms = MySet([1, 2]); ms.tag = [3]
msd = copy.deepcopy(ms)
print(type(msd).__name__, sorted(msd), msd.tag is ms.tag, repr(MySet([1])))
class MyTuple(tuple): pass
mt = MyTuple((1, [2])); mt.tag = 3
mtd = copy.deepcopy(mt)
print(mtd, mtd[1] is mt[1], mtd.tag, type(mtd).__name__)
class MyFrozen(frozenset): pass
print(copy.deepcopy(MyFrozen([1])), type(copy.deepcopy(MyFrozen([1]))).__name__)
self_list = MyList()
self_list.append(self_list)
slc = copy.deepcopy(self_list)
print(slc[0] is slc, type(slc).__name__)
""",
    """
import copy, copyreg
class R:
    def __reduce_ex__(self, protocol): return (str, ("reduced",))
print(copy.copy(R()), copy.deepcopy(R()))
class R2:
    def __reduce__(self): return (str, ("r2",))
print(copy.copy(R2()), R2().__reduce_ex__(4))
class StrReduce:
    def __reduce__(self): return "globalname"
sr = StrReduce()
print(copy.copy(sr) is sr, copy.deepcopy(sr) is sr)
class D:
    pass
copyreg.dispatch_table[D] = lambda x: (str, ("via dispatch",))
print(copy.copy(D()), copy.deepcopy(D()))
print(copy.dispatch_table is copyreg.dispatch_table)
del copyreg.dispatch_table[D]
print(type(copy.copy(D())).__name__)
class GN:
    def __new__(cls, v): obj = super().__new__(cls); obj.v = v; return obj
    def __getnewargs__(self): return (self.v,)
print(copy.deepcopy(GN(7)).v)
class GNX:
    def __new__(cls, v=0, **k):
        obj = super().__new__(cls); obj.v = v; obj.k = k; return obj
    def __getnewargs_ex__(self): return ((self.v,), {"extra": 1})
gnx = copy.deepcopy(GNX(7))
print(gnx.v, gnx.k)
class Uncopyable:
    __reduce_ex__ = None
    __reduce__ = None
for fn in [lambda: copy.copy(Uncopyable()),
           lambda: copy.deepcopy(Uncopyable())]:
    try:
        print(fn())
    except Exception as e:
        print(type(e).__name__, e)
class RexNone:
    def __init__(self): self.x = [1]
    __reduce_ex__ = None
print(copy.deepcopy(RexNone()).x)
class ReduceNone:
    __reduce__ = None
try:
    copy.copy(ReduceNone())
except Exception as e:
    print(type(e).__name__, e)
""",
    """
import copy
class MyErr(Exception): pass
me = MyErr("a", 1); me.extra = [1]
mec = copy.deepcopy(me)
print(mec.args, mec.extra, mec.extra is me.extra, type(mec).__name__)
try:
    try:
        raise ValueError("inner")
    except ValueError:
        raise RuntimeError("outer")
except RuntimeError as outer:
    copied = copy.deepcopy(outer)
    print(copied.args, copied.__cause__, copied.__context__)
g = ExceptionGroup("g", [ValueError([1]), TypeError("t")])
gc = copy.deepcopy(g)
print(gc.message, [type(e).__name__ for e in gc.exceptions],
      gc.exceptions[0].args)
from collections import OrderedDict, Counter, defaultdict, deque
class P:
    def __init__(self, x): self.x = [x]
od = OrderedDict(a=[P(1)])
odc = copy.deepcopy(od)
print(type(odc).__name__, odc["a"][0].x, odc["a"][0] is od["a"][0])
dd = defaultdict(list, {"a": [1]})
ddc = copy.deepcopy(dd)
print(type(ddc).__name__, ddc["a"], ddc["a"] is dd["a"],
      ddc.default_factory is list)
dq = deque([[1], P(2)])
dqc = copy.deepcopy(dq)
print(dqc[0], dqc[0] is dq[0], dqc[1].x)
print(copy.deepcopy(Counter("aab")))
import decimal, fractions, datetime
class MyDec(decimal.Decimal): pass
dec = MyDec("1.5")
print(copy.copy(dec) is dec, copy.deepcopy(dec) is dec)
class MyFrac(fractions.Fraction): pass
frac = MyFrac(1, 3)
print(copy.deepcopy(frac), type(copy.deepcopy(frac)).__name__,
      copy.deepcopy(frac) is frac)
class MyTD(datetime.timedelta): pass
td = MyTD(days=1); td.tag = 2
tdc = copy.deepcopy(td)
print(tdc, type(tdc).__name__, hasattr(tdc, "tag"))
""",
    """
import copy
class M:
    def __init__(self): self.items = [1]
    def meth(self): return self.items
m = M()
bm = m.meth
print(bm.__self__ is m, bm.__func__ is M.meth)
print(copy.copy(bm).__self__ is m, copy.copy(bm)())
deep_bm = copy.deepcopy(bm)
print(deep_bm.__self__ is m, deep_bm())
class SC:
    @classmethod
    def cm(cls): return cls.__name__
print(copy.copy(SC.cm)(), copy.deepcopy(SC.cm)())
def fn(): pass
print(copy.copy(fn) is fn, copy.deepcopy(fn) is fn)
print(copy.copy(M) is M, copy.deepcopy(M) is M)
print(copy.__all__, copy.Error is copy.error,
      issubclass(copy.Error, Exception))
class MyCopyError(copy.Error): pass
try:
    raise MyCopyError("boom")
except copy.error as e:
    print("caught", e)
def gen(): yield 1
import os
class WithSlots:
    @staticmethod
    def sm(): return 1
for fn in [lambda: copy.copy(gen()), lambda: copy.deepcopy(os),
           lambda: copy.copy(WithSlots.__dict__["sm"])]:
    try:
        print(fn())
    except Exception as e:
        print(type(e).__name__, e)
ns = {}
exec("from copy import *", ns)
print(sorted(k for k in ns if not k.startswith("_")))
""",
    """
import copy
class P:
    def __init__(self): self.x = [1]
p = P()
print(p.__getstate__(), p.__getstate__() is p.__dict__)
print(P.__getstate__(p))
rv = p.__reduce_ex__(4)
print(rv[0].__name__, rv[1][0].__name__, rv[2], rv[3], rv[4])
print(object.__reduce_ex__(p, 4)[2])
rv0 = p.__reduce_ex__(0)
print(rv0[0].__name__, rv0[1][0].__name__, rv0[1][1].__name__, rv0[2])
print(p.__reduce__()[0].__name__)
class Empty: pass
print(Empty().__getstate__())
class Slots:
    __slots__ = ("x", "y")
s = Slots(); s.x = 1
print(s.__getstate__(), Slots().__getstate__())
class MyList(list): pass
ml = MyList([1, 2]); ml.tag = 3
rv = ml.__reduce_ex__(4)
print(rv[0].__name__, rv[1][0].__name__, rv[2], list(rv[3]))
print(ValueError("hi").__reduce_ex__(4)[1])
e = ValueError("hi"); e.extra = 1
print(e.__getstate__(), e.__reduce_ex__(4)[2])
for fn in [lambda: p.__reduce_ex__(), lambda: p.__reduce_ex__(4, 5),
           lambda: p.__getstate__(1), lambda: p.__reduce__(1)]:
    try:
        print(fn())
    except Exception as err:
        print(type(err).__name__, err)
print(hasattr(P, "__getstate__"), hasattr(p, "__reduce_ex__"))
""",
    """
import copy
class K:
    def __init__(self, v): self.v = v
    def __hash__(self): return hash(self.v)
    def __eq__(self, other):
        return isinstance(other, K) and other.v == self.v
    def __repr__(self): return f"K({self.v})"
kd = {K(1): [1]}
kd2 = copy.deepcopy(kd)
print(kd2, list(kd2)[0] is list(kd)[0], kd2[K(1)])
st = {K(2)}
st2 = copy.deepcopy(st)
print(st2, list(st2)[0] is list(st)[0])
fs = frozenset([K(3)])
print(copy.deepcopy(fs), list(copy.deepcopy(fs))[0] is list(fs)[0])
ba = bytearray(b"ab")
bac = copy.deepcopy(ba)
print(bac, bac is ba, copy.copy(ba))
import array, datetime, re
print(copy.deepcopy(array.array("i", [1, 2])))
print(copy.deepcopy(datetime.datetime(2020, 1, 2, 3, 4)))
pattern = re.compile("a+")
print(copy.deepcopy(pattern) is pattern, copy.copy(pattern) is pattern)
import io
sio = io.StringIO("hi")
sio.read()
sio_copy = copy.deepcopy(sio)
print(sio_copy.getvalue(), sio_copy.tell())
class WithGetattr:
    def __getattr__(self, name):
        if name == "__deepcopy__":
            return lambda memo: "fabricated"
        raise AttributeError(name)
print(copy.deepcopy(WithGetattr()))
print(type(copy.copy(WithGetattr())).__name__)
""",
    """
import copy
def work(n):
    class Box:
        def __init__(self, v): self.v = [v]
        def __repr__(self): return f"Box({self.v})"
    boxes = [Box(i) for i in range(n)]
    copied = copy.deepcopy(boxes)
    copied[0].v.append(99)
    return boxes, copied, copied[0] is boxes[0]
print(work(3))
from dataclasses import dataclass
@dataclass
class Outer:
    inner: list
    name: str = "x"
def clone(o):
    result = copy.deepcopy(o)
    result.inner.append("new")
    return o, result
print(clone(Outer([1, 2])))
class Counter:
    def __init__(self): self.count = [0]
    def bump(self):
        self.count[0] += 1
        return copy.deepcopy(self).count
print(Counter().bump())
print([copy.deepcopy([i, [i]]) for i in range(3)])
""",
    # pickle: protocols 0-5, byte for byte like CPython
    """
import pickle
objs = [None, True, False, 0, 1, 255, 256, 65535, 65536, -1,
        -2**31, 2**31 - 1, 2**70, -(2**70), 1.5, -0.0,
        float('inf'), 'hi', 'hi \\u00e9', 'a\\nb', '\\\\', '',
        'x' * 300, b'ab', b'\\xff\\x00', b'', bytearray(b'ab'),
        [], [1, 2], [1], (), (1,), (1, 2, 3), (1, 2, 3, 4),
        {}, {'a': 1}, {'a': 1, 'b': 2}, {1, 2}, set(),
        frozenset([1]), frozenset(), 1 + 2j, Ellipsis,
        NotImplemented, slice(1, 2), range(3), range(1, 9, 2)]
for p in range(6):
    for o in objs:
        b = pickle.dumps(o, p)
        r = pickle.loads(b)
        print(p, repr(o)[:40], b, repr(r)[:40], r == o)
print(pickle.DEFAULT_PROTOCOL, pickle.HIGHEST_PROTOCOL)
print(pickle.dumps(256, -1), pickle.dumps(256, None))
""",
    """
import pickle
class C:
    def __init__(self, x): self.x = x
    def __repr__(self): return f'C({self.x})'
class S:
    __slots__ = ('a', 'b')
    def __init__(self): self.a = 1; self.b = 2
    def __repr__(self): return f'S({self.a},{self.b})'
class Both:
    __slots__ = ('a', '__dict__')
    def __init__(self): self.a = 1; self.b = 2
    def __repr__(self): return f'Both({self.a},{self.b})'
for p in range(6):
    for o in [C(3), S(), Both()]:
        try:
            b = pickle.dumps(o, p)
            print(p, b, pickle.loads(b))
        except Exception as e:
            print(p, type(e).__name__, e)
""",
    """
import pickle
class MyInt(int): pass
class MyStr(str): pass
class MyList(list): pass
class MyDict(dict): pass
class MySet(set): pass
objs = [MyInt(5), MyStr('hi'), MyList([1, 2]), MyDict(a=1),
        MySet([1, 2])]
objs[2].extra = 'e'
objs[3].extra = 'd'
for p in range(6):
    for o in objs:
        b = pickle.dumps(o, p)
        r = pickle.loads(b)
        print(p, type(o).__name__, b, type(r).__name__, r,
              getattr(r, 'extra', None))
""",
    """
import pickle
def f(x): return x + 1
class C:
    def m(self, x): return x * 2
    @classmethod
    def cm(cls, x): return x * 3
    @staticmethod
    def sm(x): return x * 4
print(pickle.loads(pickle.dumps(f))(4))
print(pickle.loads(pickle.dumps(C)) is C,
      pickle.loads(pickle.dumps(C.m))(C(), 5))
print(pickle.loads(pickle.dumps(C().m))(5),
      pickle.loads(pickle.dumps(C.cm))(5),
      pickle.loads(pickle.dumps(C.sm))(5))
for o in [int, str, list, dict, len, print, getattr, object,
          ValueError, slice, property, open]:
    print(o.__name__, pickle.loads(pickle.dumps(o)) is o,
          pickle.dumps(o, 4))
import math
print(pickle.loads(pickle.dumps(math.sqrt))(16),
      pickle.dumps(math.sqrt, 4))
class Outer:
    class Inner:
        def __init__(self): self.v = 9
print(pickle.loads(pickle.dumps(Outer.Inner))().v,
      pickle.dumps(Outer.Inner, 4))
""",
    """
import pickle
x = []
x.append(x)
x.append(1)
for p in range(6):
    y = pickle.loads(pickle.dumps(x, p))
    print(p, y[0] is y, y[1], pickle.dumps(x, p))
d = {}
d['self'] = d
print(pickle.loads(pickle.dumps(d))['self'] is
      pickle.loads(pickle.dumps(d)))
shared = [1, 2]
y = pickle.loads(pickle.dumps([shared, shared]))
print(y[0] is y[1])
s = 'hello world hello'
y = pickle.loads(pickle.dumps([s, s]))
print(y[0] is y[1], pickle.dumps([s, s], 4))
class Node:
    def __init__(self): self.child = None
a = Node(); b = Node(); a.child = b; b.child = a
print(pickle.loads(pickle.dumps(a)).child.child is
      pickle.loads(pickle.dumps(a)).child.child)
r = pickle.loads(pickle.dumps(a))
print(r.child.child is r)
""",
    """
import pickle
class C:
    def __init__(self): self.x = 1
    def __getstate__(self): return {'x': self.x * 10}
    def __setstate__(self, state): self.x = state['x'] + 1
print(pickle.loads(pickle.dumps(C())).x, pickle.dumps(C(), 4))
class R:
    def __reduce__(self): return (len, ([1, 2, 3],))
print(pickle.loads(pickle.dumps(R())), pickle.dumps(R(), 4))
class R2:
    def __reduce_ex__(self, proto): return (str, (proto,))
print([pickle.loads(pickle.dumps(R2(), p)) for p in range(6)])
class Bad:
    def __reduce__(self): return 42
try:
    pickle.dumps(Bad())
except Exception as e:
    print(type(e).__name__, e)
class Bad2:
    def __reduce__(self): return (len,)
try:
    pickle.dumps(Bad2())
except Exception as e:
    print(type(e).__name__, e)
class G:
    def __getnewargs__(self): return (7,)
    def __new__(cls, x):
        o = super().__new__(cls); o.x = x; return o
for p in range(6):
    b = pickle.dumps(G(7), p)
    print(p, b, pickle.loads(b).x)
class H:
    def __getnewargs_ex__(self): return (1,), {'y': 2}
    def __new__(cls, x, y=0):
        o = super().__new__(cls); o.x = x; o.y = y; return o
for p in (4, 5):
    b = pickle.dumps(H(1, y=2), p)
    r = pickle.loads(b)
    print(p, b, r.x, r.y)
""",
    """
import pickle, io
buf = io.BytesIO()
pickle.dump([1, 2], buf)
pickle.dump({'a': 3}, buf, protocol=0)
buf.seek(0)
print(pickle.load(buf), pickle.load(buf))
buf = io.BytesIO()
p = pickle.Pickler(buf, protocol=2)
p.dump('x'); p.dump('x')
print(buf.getvalue(), p.bin, p.fast)
buf.seek(0)
u = pickle.Unpickler(buf)
print(u.load(), u.load())
print(issubclass(pickle.PicklingError, pickle.PickleError),
      issubclass(pickle.UnpicklingError, pickle.PickleError))
class P(pickle.Pickler):
    def persistent_id(self, obj):
        return ('id', 1) if obj == 42 else None
class U(pickle.Unpickler):
    def persistent_load(self, pid):
        print('pid', pid)
        return 99
buf = io.BytesIO()
P(buf).dump([42, 43])
print(buf.getvalue(), U(io.BytesIO(buf.getvalue())).load())
try:
    pickle.loads(buf.getvalue())
except Exception as e:
    print(type(e).__name__, e)
class Blocker(pickle.Unpickler):
    def find_class(self, module, name):
        raise pickle.UnpicklingError('blocked ' + module)
try:
    Blocker(io.BytesIO(pickle.dumps(len))).load()
except Exception as e:
    print(type(e).__name__, e)
""",
    """
import pickle
for bad in [pickle]:
    try:
        pickle.dumps(bad)
    except Exception as e:
        print(type(e).__name__, e)
def make():
    class C: pass
    return C
for o in [make(), make()()]:
    try:
        pickle.dumps(o)
    except Exception as e:
        print(type(e).__name__, e)
for data in [b'', b'x', b'\\x80\\x63N.']:
    try:
        pickle.loads(data)
    except Exception as e:
        print(type(e).__name__, e)
try:
    pickle.loads('hi')
except Exception as e:
    print(type(e).__name__, e)
try:
    pickle.dumps(1, 99)
except Exception as e:
    print(type(e).__name__, e)
print(pickle.loads(b'I42\\n.'))
print(pickle.loads(b'(lp0\\nI1\\naI2\\na.'))
print(pickle.loads(
    b'c__builtin__\\nset\\np0\\n((lp1\\nI1\\naI2\\natp2\\nRp3\\n.'))
print(pickle.loads(b"S'hi'\\n."), pickle.loads(b"S'hi'\\n.",
      encoding='bytes'))
try:
    pickle.loads(b'c__builtin__\\nset\\np0\\n((lp1\\nI1\\natp2\\nRp3\\n.',
                 fix_imports=False)
except Exception as e:
    print(type(e).__name__, e)
""",
    """
import pickle, dataclasses, enum
@dataclasses.dataclass
class P:
    x: int
    y: int = 2
for p in range(6):
    b = pickle.dumps(P(1), p)
    print(p, b, pickle.loads(b))
@dataclasses.dataclass(frozen=True, slots=True)
class Q:
    x: int
print(pickle.loads(pickle.dumps(Q(3))), pickle.dumps(Q(3), 4))
class Color(enum.Enum):
    RED = 1
    BLUE = 2
for p in (0, 4):
    b = pickle.dumps(Color.RED, p)
    print(p, b, pickle.loads(b), pickle.loads(b) is Color.RED)
class E(Exception): pass
for o in [ValueError('bad'), E('oops', 2), KeyError('k')]:
    for p in (0, 4):
        b = pickle.dumps(o, p)
        r = pickle.loads(b)
        print(p, b, type(r).__name__, r.args)
""",
    """
import pickle, json, copy
print(pickle.loads(pickle.dumps(json.dumps))({'a': 1}))
print(pickle.loads(pickle.dumps(copy.deepcopy))([1, [2]]))
print(pickle.dumps(pickle.dumps, 4))
print(pickle.loads(pickle.dumps(pickle.dumps))([3]))
print(pickle.loads(pickle.dumps(json.JSONEncoder))()
      .encode({'a': 1}))
print(pickle.loads(pickle.dumps(json.JSONEncoder().encode))
      ({'b': 2}))
type Alias = int
print(pickle.dumps(Alias, 4),
      pickle.loads(pickle.dumps(Alias)) is Alias)
class C[T]: pass
print(pickle.dumps(C[int], 4), pickle.loads(pickle.dumps(C[int])))
from typing import TypeVar
T = TypeVar('T')
print(pickle.dumps(T, 4), pickle.loads(pickle.dumps(T)) is T)
pb = pickle.PickleBuffer(b'abc')
print(bytes(pb), pickle.dumps(pb, 5),
      pickle.loads(pickle.dumps(pb, 5)))
bufs = []
data = pickle.dumps(pb, 5, buffer_callback=bufs.append)
print(data, len(bufs),
      bytes(pickle.loads(data, buffers=bufs).raw()))
try:
    pickle.loads(data)
except Exception as e:
    print(type(e).__name__, e)
""",
    # private name mangling (v0.32.0)
    """
class Account:
    __rate = 2
    def __init__(self, balance):
        self.__balance = balance
    def __fee(self):
        return self.__balance * self.__rate
    def total(self):
        return self.__balance + self.__fee()
a = Account(100)
print(a.total(), a._Account__balance, Account._Account__rate)
print(hasattr(a, '__balance'), hasattr(Account, '__rate'))
print(sorted(k for k in vars(Account) if 'rate' in k or 'fee' in k))
print(Account._Account__fee.__name__, Account._Account__fee.__qualname__)
class Sub(Account):
    __rate = 10
    def sub_total(self):
        return self._Account__balance * self.__rate
print(Sub(5).total(), Sub(5).sub_total())
class Base:
    def __who(self):
        return 'base'
    def call(self):
        return self.__who()
class Child(Base):
    def __who(self):
        return 'child'
print(Child().call(), Child()._Child__who())
""",
    """
class A:
    __x = 1
    __y_ = 2
    __z__ = 3
    ___w = 4
    def m(self, __p=5, *, __q=6):
        __local = 7
        return __p, __q, __local, sorted(locals())
a = A()
print([k for k in sorted(vars(A)) if k in
       ('_A__x', '_A__y_', '__z__', '_A___w')])
print(a.m(), a.m(10, _A__q=11))
try:
    a.m(__p=10)
except TypeError as e:
    print('TypeError', str(e).split('.')[-1])
print(dict(__x=1))
class _B:
    __x = 1
class __C:
    __x = 2
class ___:
    __x = 3
print(_B._B__x, __C._C__x, [k for k in vars(___) if 'x' in k])
class Outer:
    class __Inner:
        __v = 8
        def get(self):
            return self.__v
    def make(self):
        return self.__Inner
inner = Outer().make()
print(inner.__name__, inner.__qualname__, inner().get())
print([k for k in vars(Outer) if 'Inner' in k],
      [k for k in vars(inner) if 'v' in k])
""",
    """
class Counter:
    __slots__ = ('__count', 'label')
    def __init__(self, label):
        self.__count = 0
        self.label = label
    def bump(self):
        self.__count += 1
        return self.__count
c = Counter('x')
print(c.bump(), c.bump(), c.label, c._Counter__count)
print(Counter.__slots__, sorted(k for k in vars(Counter)
      if 'count' in k or k == 'label'))
print(Counter._Counter__count, Counter.label)
print(c.__getstate__())
try:
    print(c.__count)
except AttributeError as e:
    print('AttributeError', e)
import copy, pickle
print(copy.deepcopy(c)._Counter__count,
      pickle.loads(pickle.dumps(c))._Counter__count)
class A:
    __slots__ = ('__x',)
    def __init__(self):
        self.__x = 1
    def get(self):
        return self.__x
class B(A):
    __slots__ = ('__x',)
    def __init__(self):
        A.__init__(self)
        self.__x = 2
    def getb(self):
        return self.__x
b = B()
print(b.get(), b.getb(), b.__getstate__())
print(copy.deepcopy(b).get(), copy.deepcopy(b).getb())
Dyn = type('Dyn', (), {'__slots__': ('__y',)})
d = Dyn()
d._Dyn__y = 9
print(d._Dyn__y, sorted(k for k in vars(Dyn) if 'y' in k))
try:
    class Bad:
        __slots__ = ('__y',)
        __y = 1
except ValueError as e:
    print('ValueError', e)
class S1:
    __slots__ = '__y'
    def __init__(self):
        self.__y = 1
class S2:
    __slots__ = {'__y': 'doc', 'z': 'doc2'}
    def __init__(self):
        self.__y = 2
print(S1.__slots__, S1()._S1__y, S2.__slots__, S2()._S2__y)
class Dup:
    __slots__ = ('__x', '_Dup__x', '__x')
dup = Dup()
dup._Dup__x = 6
print(Dup.__slots__, dup._Dup__x,
      sorted(k for k in vars(Dup) if 'x' in k))
""",
    """
__g = 10
class E:
    global __g
    __g = 20
    try:
        raise ValueError('x')
    except ValueError as __e:
        saved = type(__e).__name__
    for __i in range(2):
        pass
    import os as __os
    from os import path as __path
    __a, *__b = 1, 2, 3
    __w = (__v := 4)
    __ann: int = 5
    __only: int
print(__g, _E__g if False else globals().get('_E__g'))
print(sorted(k for k in vars(E) if not k.startswith('__')))
print(E.saved, E._E__i, E._E__a, E._E__b, E._E__w, E._E__v)
print(E.__annotations__)
class P:
    def __init__(self, v):
        self.__x = v
    def test(self, obj):
        match obj:
            case P(__x=__cap):
                return ('kw', __cap)
            case _:
                return 'no'
print(P(1).test(P(2)))
class Color:
    __RED = 1
    def test(self, v):
        match v:
            case Color.__RED:
                return 'red'
            case [__first, *__rest]:
                return __first, __rest
            case _:
                return 'no'
print(Color().test(1), Color().test([7, 8, 9]))
""",
    """
class N:
    __x = 5
    def m(self):
        def inner():
            return self.__x
        f = lambda __p=1: self.__x + __p
        vals = [self.__x + __i for __i in range(2)]
        total = 0
        for __i in range(3):
            total += __i
        try:
            raise ValueError
        except ValueError as __e:
            caught = type(__e).__name__
        return inner(), f(), vals, total, caught, f"{self.__x=}"
    def make(self):
        class __Local:
            __v = 3
            def get(self):
                return self.__v
        return __Local
print(N().m())
local = N().make()
print(local.__name__, local.__qualname__, local().get())
def outer():
    class Hidden:
        __x = 1
        def get(self):
            __y = 2
            return self.__x + __y
    return Hidden().get()
print(outer())
class D:
    __x = 1
    def m(self):
        self.__x += 10
        value = self.__x
        del self.__x
        return value, vars(self)
print(D().m())
""",
    """
import dataclasses
@dataclasses.dataclass
class Point:
    __x: int = 3
    y: int = 4
    def get(self):
        return self.__x
p = Point()
print(p, p.get(), p._Point__x, Point.__match_args__)
print([f.name for f in dataclasses.fields(Point)])
@dataclasses.dataclass(slots=True)
class SlotPoint:
    __x: int = 3
    def get(self):
        return self.__x
sp = SlotPoint(9)
print(sp, sp.get(), SlotPoint.__slots__)
print(sorted(k for k in vars(SlotPoint) if 'x' in k))
import copy
print(copy.deepcopy(sp).get())
@dataclasses.dataclass(frozen=True, slots=True)
class Frozen:
    __x: int = 1
print(copy.deepcopy(Frozen(2))._Frozen__x)
""",
    """
class G[__W]:
    __y: __W = None
    x = __W
    def m(self, v: __W) -> __W:
        return v
    def who(self):
        return __W
print(G.x, G.__type_params__, G.m.__annotations__)
print(G().m(4), G().who(),
      sorted(k for k in vars(G) if 'y' in k))
class A:
    def m[__U](self, v: __U) -> __U:
        return __U
    def shadow(self):
        __U = 9
        return __U, sorted(locals())
print(A().m(1), A.m.__type_params__, A().shadow())
class S[__W]:
    __W = 5
    x = __W
    def m(self):
        return __W
print(S.x, S().m())
class T:
    type __Alias = int
    type Alias2[__U] = list[__U]
print([k for k in vars(T) if 'Alias' in k],
      T._T__Alias.__name__, T.Alias2.__value__)
__Base = int
_Bound__Base = str
class Bound[__T: __Base]:
    pass
print(Bound.__type_params__[0].__bound__)
_Inner__Base = bytes
class Outer2:
    __Base = float
    class Inner[__T: __Base]:
        pass
print(Outer2.Inner.__type_params__[0].__bound__)
""",
    """
class Box:
    def __init__(self, v):
        self.__v = v
    @property
    def v(self):
        return self.__v * 2
    @v.setter
    def v(self, value):
        self.__v = value
b = Box(3)
print(b.v, vars(b))
b.v = 10
print(b.v, b._Box__v)
class Registry:
    __items = []
    @classmethod
    def add(cls, item):
        cls.__items.append(item)
        return list(cls.__items)
    @staticmethod
    def __secret():
        return 'shh'
    @classmethod
    def reveal(cls):
        return cls.__secret()
print(Registry.add(1), Registry.add(2), Registry.reveal())
print([k for k in vars(Registry) if 'items' in k
       or 'secret' in k])
""",
    """
from __future__ import annotations
import asyncio, enum
class A:
    __x: __Missing = 1
    def m(self, __p: __Missing) -> __Missing:
        return __p
    async def am(self):
        __y = 2
        return self.__x + __y
    def gen(self):
        yield self.__x
print(A.__annotations__, A.m.__annotations__, A().m(2))
print(asyncio.run(A().am()), list(A().gen()))
class Color(enum.Enum):
    __RED = 1
    BLUE = 2
print(list(Color), [k for k in vars(Color) if 'RED' in k])
class Meta(type):
    def __new__(mcls, name, bases, ns, **kw):
        print('meta', name, sorted(k for k in ns if 'x' in k), kw)
        return super().__new__(mcls, name, bases, ns)
class B(metaclass=Meta, __opt=1):
    __x = 1
print(B._B__x)
""",
    # Host protocol delegation: library code sees interpreted
    # objects the way CPython would (itertools, operator,
    # contextlib, functools), and exceptions raised in
    # interpreted code reach host except clauses as themselves.
    """
import itertools, operator
class Bag:
    def __init__(self, items): self.items = items
    def __iter__(self): return iter(self.items)
    def __len__(self): return len(self.items)
    def __contains__(self, x): return x in self.items
    def __getitem__(self, i): return self.items[i]
bag = Bag([3, 1, 2])
print(list(itertools.chain(bag, [4])), sum(bag),
      list(itertools.accumulate(bag)))
print(operator.length_hint(bag), operator.contains(bag, 1),
      operator.itemgetter(0)(bag), operator.truth(Bag([])))
class Seq:
    def __getitem__(self, i):
        if i >= 3: raise IndexError
        return i * 10
print(list(itertools.chain(Seq(), [99])), list(Seq()))
class Counter:
    def __init__(self): self.n = 0
    def __iter__(self): return self
    def __next__(self):
        self.n += 1
        if self.n > 3: raise StopIteration
        return self.n
print(list(itertools.islice(Counter(), 2)), list(Counter()))
""",
    """
import operator, functools
class Vec:
    def __init__(self, v): self.v = v
    def __add__(self, o): return Vec(self.v + o.v)
    def __radd__(self, o): return Vec(o + self.v)
    def __mul__(self, n): return Vec(self.v * n)
    def __neg__(self): return Vec(-self.v)
    def __call__(self, x): return self.v + x
    def __repr__(self): return 'Vec(%d)' % self.v
print(operator.add(Vec(1), Vec(2)), operator.add(10, Vec(2)),
      operator.mul(Vec(3), 4), operator.neg(Vec(5)))
print(sum([Vec(1), Vec(2)]), list(map(Vec(100), [1, 2])))
print(functools.partial(Vec(7))(3))
class Named:
    x = 10
    def __init__(self): self.y = 20
    def greet(self, who): return 'hi ' + who
print(operator.attrgetter('x')(Named()),
      operator.attrgetter('y')(Named()),
      operator.methodcaller('greet', 'bob')(Named()))
print(operator.attrgetter('x')(Named), Named.__name__)
print(list(map(Named, [])),
      functools.partial(Named)().y)
""",
    """
import collections.abc as abc
class It:
    def __iter__(self): return iter([])
class Sized:
    def __len__(self): return 0
class Both(It):
    def __next__(self): raise StopIteration
class Plain: pass
class Eq:
    def __eq__(self, o): return True
class Callable:
    def __call__(self): pass
class Awaitable:
    def __await__(self): yield
print(isinstance(It(), abc.Iterable),
      isinstance(Sized(), abc.Sized),
      isinstance(Both(), abc.Iterator),
      isinstance(Plain(), abc.Iterable),
      isinstance(Plain(), abc.Sized),
      isinstance(Plain(), abc.Hashable),
      isinstance(Eq(), abc.Hashable),
      isinstance(Callable(), abc.Callable),
      isinstance(Awaitable(), abc.Awaitable))
print(issubclass(It, abc.Iterable),
      issubclass(Plain, abc.Iterable),
      isinstance(It, abc.Callable))
class Registered: pass
abc.Sequence.register(Registered)
class Sub(Registered): pass
print(isinstance(Registered(), abc.Sequence),
      isinstance(Registered(), abc.Sized),
      isinstance(Sub(), abc.Sequence),
      issubclass(Registered, abc.Iterable))
@abc.Container.register
class Box: pass
print(isinstance(Box(), abc.Container))
""",
    """
import collections.abc as abc
class Mapping(abc.Mapping):
    def __init__(self, data): self.data = data
    def __getitem__(self, k): return self.data[k]
    def __iter__(self): return iter(self.data)
    def __len__(self): return len(self.data)
m = Mapping({'x': 1, 'y': 2})
print(m.get('x'), m.get('z', 9), list(m.keys()),
      list(m.items()), 'x' in m)
print(m == Mapping({'x': 1, 'y': 2}), m == {'x': 1, 'y': 2},
      dict(m), {**m})
print(isinstance(m, abc.Mapping), isinstance(m, abc.Iterable))
class Sequence(abc.Sequence):
    def __len__(self): return 3
    def __getitem__(self, i):
        if i >= 3 or i < -3: raise IndexError
        return [10, 20, 30][i]
s = Sequence()
print(list(s), s.index(20), s.count(10), 20 in s,
      list(reversed(s)))
class Set(abc.Set):
    def __contains__(self, x): return x in (1, 2)
    def __iter__(self): return iter([1, 2])
    def __len__(self): return 2
st = Set()
print(st == {1, 2}, st < {1, 2, 3}, st <= {1, 2},
      st.isdisjoint([9]))
try:
    hash(st)
except TypeError as e:
    print(e)
""",
    """
import collections.abc as abc
class MutableSequence(abc.MutableSequence):
    def __init__(self): self.data = [1, 2]
    def __len__(self): return len(self.data)
    def __getitem__(self, i): return self.data[i]
    def __setitem__(self, i, v): self.data[i] = v
    def __delitem__(self, i): del self.data[i]
    def insert(self, i, v): self.data.insert(i, v)
s = MutableSequence()
s.append(3); s.extend([4]); s += [5]
print(list(s), s.pop(), list(s))
s.remove(2); s.reverse()
print(list(s), s.index(3))
class MutableMapping(abc.MutableMapping):
    def __init__(self): self.data = {}
    def __getitem__(self, k): return self.data[k]
    def __setitem__(self, k, v): self.data[k] = v
    def __delitem__(self, k): del self.data[k]
    def __iter__(self): return iter(self.data)
    def __len__(self): return len(self.data)
m = MutableMapping()
m['a'] = 1; m.update(b=2)
print(dict(m), m.pop('a'), m.setdefault('c', 3), dict(m))
class MutableSet(abc.MutableSet):
    def __init__(self): self.data = set()
    def __contains__(self, x): return x in self.data
    def __iter__(self): return iter(self.data)
    def __len__(self): return len(self.data)
    def add(self, x): self.data.add(x)
    def discard(self, x): self.data.discard(x)
st = MutableSet()
st.add(1); st |= {2, 3}
print(sorted(st))
st.remove(2)
print(sorted(st), st.pop() in (1, 3), sorted(st))
""",
    """
import contextlib
def boom():
    raise ValueError('bad')
with contextlib.suppress(ValueError):
    boom()
print('suppressed')
class Resource:
    def __enter__(self):
        print('enter')
        return 5
    def __exit__(self, *args):
        print('exit', args[0].__name__)
        return True
with contextlib.ExitStack() as stack:
    print(stack.enter_context(Resource()))
    raise KeyError('k')
print('after')
@contextlib.contextmanager
def managed():
    print('in')
    yield 7
    print('out')
with managed() as value:
    print(value)
""",
    """
import pprint, operator
class C:
    def __repr__(self): return 'see'
    def __str__(self): return 'ess'
print([C()], {'k': C()}, pprint.pformat([C()]))
print(str(C()), format(C()), '{}'.format(C()))
class Idx:
    def __index__(self): return 2
print([10, 20, 30][Idx()], list(range(Idx())),
      operator.index(Idx()))
class Num:
    def __int__(self): return 42
    def __float__(self): return 1.5
    def __complex__(self): return 2 + 3j
print(int(Num()), float(Num()), complex(Num()))
class Fmt:
    def __format__(self, spec): return 'fmt[' + spec + ']'
print(format(Fmt(), '>5'), '{:x}'.format(Fmt()))
class Dyn:
    def __getattr__(self, name): return 'dyn:' + name
print(operator.attrgetter('anything')(Dyn()))
""",
    """
# A host base class's mixin methods are inherited, and a
# subclass of an interpreted class still registers / matches
# ABC hooks through its own methods.
import collections.abc as abc
class Base(abc.Sequence):
    def __len__(self): return 2
    def __getitem__(self, i):
        if i >= 2: raise IndexError
        return i + 1
class Derived(Base):
    pass
d = Derived()
print(list(d), d.index(2), isinstance(d, abc.Sequence))
try:
    class Incomplete(abc.Sequence):
        pass
    Incomplete()
except TypeError as e:
    print(e)
class WithInit(abc.Mapping):
    def __init__(self): self.data = {'a': 1}
    def __getitem__(self, k): return self.data[k]
    def __iter__(self): return iter(self.data)
    def __len__(self): return 1
print(WithInit().get('a'), WithInit().get('b', 'none'))
""",
    """
# Exceptions from interpreted callbacks reach host library
# except clauses; sorted/heapq/min/max compare through the
# interpreted dunders.
import heapq
class Item:
    def __init__(self, v): self.v = v
    def __lt__(self, o): return self.v < o.v
    def __repr__(self): return 'Item(%d)' % self.v
items = [Item(3), Item(1), Item(2)]
print(sorted(items), min(items), max(items))
heapq.heapify(items)
print(heapq.heappop(items), heapq.heappop(items))
def key(item):
    if item.v == 2:
        raise ValueError('two')
    return item.v
try:
    sorted([Item(1), Item(2)], key=key)
except ValueError as e:
    print('caught', e)
import itertools
def gen():
    yield 1
    raise RuntimeError('gen boom')
try:
    list(itertools.chain(gen(), [2]))
except RuntimeError as e:
    print('caught', e)
""",
    # inspect, implemented in Pyroboros itself: signature and
    # friends recognise interpreted functions/classes, and
    # __doc__ exists for modules, classes and functions.
    """
import inspect
def f(a, /, b=2, *args, c, d=4, **kw) -> int:
    "doc f"
    return a
print(inspect.signature(f), inspect.signature(lambda x, y=1: x))
print([(p.name, p.kind.name, p.default) for p in
       inspect.signature(f).parameters.values()])
sig = inspect.signature(f)
print(sig.bind(1, c=3).arguments, sig.bind_partial(1).arguments)
try:
    sig.bind(1)
except TypeError as e:
    print('bind err', e)
class C:
    "doc C"
    def m(self, y=3): return y
    @classmethod
    def cm(cls, z): return z
    @staticmethod
    def sm(w=1): return w
print(inspect.signature(C), inspect.signature(C.m),
      inspect.signature(C().m), inspect.signature(C.cm),
      inspect.signature(C.sm))
print(inspect.getdoc(f), inspect.getdoc(C), f.__doc__, C.__doc__)
""",
    """
import inspect, functools, dataclasses
def orig(a, b=2) -> int:
    "orig doc"
    return a
@functools.wraps(orig)
def wrap(*args, **kwargs):
    return orig(*args, **kwargs)
print(inspect.signature(wrap),
      inspect.signature(wrap, follow_wrapped=False),
      inspect.unwrap(wrap) is orig, wrap.__name__, wrap.__doc__)
print(inspect.signature(functools.partial(orig, 1)),
      inspect.signature(functools.partial(orig, b=9)))
class WithInit:
    def __init__(self, a, b=2): pass
class WithNew:
    def __new__(cls, a): return super().__new__(cls)
class Both:
    def __new__(cls, a): return super().__new__(cls)
    def __init__(self, b): pass
class Callable:
    def __call__(self, x, y=2): return x
print(inspect.signature(WithInit), inspect.signature(WithNew),
      inspect.signature(Both), inspect.signature(Callable()),
      inspect.signature(Callable))
@dataclasses.dataclass
class Point:
    x: int
    y: str = 'a'
    z: list = dataclasses.field(default_factory=list)
print(inspect.signature(Point))
""",
    """
import inspect
class C:
    x = 1
    def __init__(self): self.y = 2
    def m(self): pass
    @classmethod
    def cm(cls): pass
    @staticmethod
    def sm(): pass
    @property
    def p(self): return 9
print(inspect.isfunction(C.m), inspect.ismethod(C().m),
      inspect.isclass(C), inspect.ismodule(inspect),
      inspect.isfunction(len), inspect.isbuiltin(len),
      inspect.isroutine(C().m))
print([n for n, v in inspect.getmembers(C)])
print([n for n, v in inspect.getmembers(C, inspect.isfunction)])
print([n for n, v in inspect.getmembers(C())
       if not n.startswith('__')])
print(type(inspect.getattr_static(C, 'm')).__name__,
      type(inspect.getattr_static(C, 'p')).__name__,
      type(inspect.getattr_static(C, 'cm')).__name__,
      inspect.getattr_static(C(), 'y'),
      inspect.getattr_static(C, 'missing', 'dflt'))
print([(a.name, a.kind) for a in inspect.classify_class_attrs(C)
       if a.name in ('x', 'm', 'cm', 'sm', 'p')])
""",
    """
import inspect
def f(a, b=2, *args, c, d=4, **kw) -> int:
    return a
print(inspect.getfullargspec(f))
class C:
    def __init__(self, a, b=2): pass
    def m(self, y=3): pass
print(inspect.getfullargspec(C), inspect.getfullargspec(C(1).m))
print(inspect.getcallargs(f, 1, c=3))
def g(x: 'int') -> 'str': pass
print(inspect.signature(g), inspect.signature(g, eval_str=True))
print(inspect.get_annotations(g),
      inspect.get_annotations(g, eval_str=True))
class Ann:
    x: int
    y: 'str'
print(inspect.get_annotations(Ann),
      inspect.get_annotations(Ann, eval_str=True))
print(inspect.Signature.from_callable(f))
""",
    """
"module doc here"
import inspect
def f():
    "doc f"
    return 1
f.custom = 1
print(__doc__, f.__dict__, f.custom, inspect.getdoc(f))
del f.custom
print(f.__dict__)
def h(a, b=2):
    return b
h.__defaults__ = (9,)
print(h(1), h.__defaults__, inspect.signature(h))
def k(a, *, b=2):
    return b
k.__kwdefaults__ = {'b': 7}
print(k(1), inspect.signature(k))
class A:
    "doc A"
class B(A):
    pass
print(B.__doc__, inspect.getdoc(B), inspect.getdoc(A()))
f.__doc__ = 'new doc'
print(f.__doc__, inspect.getdoc(f))
""",
    """
class C:
    x = 1
    def m(self): pass
    @property
    def p(self): return 9
print(dir(C))
print(dir(C()))
def f(a, b=2):
    return a
f.custom = 1
print(dir(f), dir(C().m))
class S:
    __slots__ = ('x',)
print(dir(S), dir(S()))
import collections.abc as abc
class Seq(abc.Sequence):
    def __len__(self): return 0
    def __getitem__(self, i): raise IndexError
print(dir(Seq()))
class MyInt(int): pass
print(len(dir(MyInt(1))), 'real' in dir(MyInt(1)))
print(f.__code__.co_name, f.__code__.co_varnames,
      f.__code__.co_argcount, 'C' in f.__globals__)
def outer():
    y = 5
    def inner(): return y
    return inner
print(outer().__closure__[0].cell_contents,
      outer().__code__.co_freevars, f.__closure__)
""",
    """
import inspect
def f(a):
    return a
f.__signature__ = inspect.Signature([
    inspect.Parameter('z', inspect.Parameter.POSITIONAL_ONLY,
                      default=9)])
print(inspect.signature(f))
class C:
    __signature__ = inspect.Signature([
        inspect.Parameter('q',
                          inspect.Parameter.POSITIONAL_OR_KEYWORD)])
    def __init__(self, a): pass
print(inspect.signature(C))
for obj in [42, int]:
    try:
        inspect.signature(obj)
    except (TypeError, ValueError) as e:
        print(type(e).__name__, e)
class MyInt(int): pass
class MyList(list): pass
for cls in [MyInt, MyList]:
    try:
        print(cls.__name__, inspect.signature(cls))
    except ValueError as e:
        print(cls.__name__, type(e).__name__, e)
class P:
    @property
    def p(self): return 1
try:
    inspect.signature(vars(P)['p'])
except TypeError as e:
    print('property sig', type(e).__name__)
print(inspect.signature(len), inspect.signature(object))
""",
    """
import inspect
class A: pass
class B(A): pass
class D(A): pass
print([c.__name__ for c in inspect.getmro(B)])
tree = inspect.getclasstree([A, B, D])
print(tree[0][0].__name__, tree[1][0][0].__name__,
      [entry[0].__name__ for entry in tree[1][1]])
def f(a):
    return a
print(inspect.getfile(f), inspect.getmodule(f).__name__,
      inspect.getmodule(A).__name__)
try:
    inspect.getsource(f)
except OSError as e:
    print('getsource', type(e).__name__, e)
import abc
class Ab(abc.ABC):
    @abc.abstractmethod
    def m(self): pass
print(inspect.isabstract(Ab), inspect.isabstract(A))
class S:
    __slots__ = ('x',)
print(inspect.ismemberdescriptor(vars(S)['x']),
      inspect.isdatadescriptor(vars(S)['x']))
""",
    """
import inspect
async def af(x): pass
def gf(x): yield x
async def agf(x): yield x
class C:
    async def am(self): pass
    def gm(self): yield 1
print(inspect.iscoroutinefunction(af),
      inspect.isgeneratorfunction(gf),
      inspect.isasyncgenfunction(agf),
      inspect.iscoroutinefunction(C().am),
      inspect.isgeneratorfunction(C().gm))
gen = gf(1)
print(inspect.isgenerator(gen), inspect.getgeneratorstate(gen))
next(gen)
print(inspect.getgeneratorstate(gen))
try:
    next(gen)
except StopIteration:
    pass
print(inspect.getgeneratorstate(gen))
coro = af(1)
print(inspect.iscoroutine(coro), inspect.isawaitable(coro))
coro.close()
agen = agf(1)
print(inspect.isasyncgen(agen))
""",
    # interpreted frame objects (v0.35.0)
    """
import inspect, sys
def inner(x):
    fr = inspect.currentframe()
    print(fr.f_code.co_name, fr.f_lineno, fr.f_back.f_code.co_name,
          fr.f_back.f_lineno, sorted(fr.f_locals), fr.f_locals['x'])
    print(sys._getframe(0) is fr, sys._getframe(1).f_code.co_name,
          sys._getframe(2).f_code.co_name)
    print(inspect.isframe(fr), type(fr).__name__,
          fr.f_globals['__name__'], type(fr.f_builtins).__name__)
    return fr
def outer():
    return inner(41)
fr = outer()
print('after return', fr.f_code.co_name, fr.f_lineno,
      fr.f_back.f_code.co_name, sorted(fr.f_locals),
      fr.f_locals['x'])
try:
    sys._getframe(10000)
except ValueError as e:
    print(type(e).__name__, e)
try:
    sys._getframe('x')
except TypeError as e:
    print(type(e).__name__, e)
print(inspect.currentframe().f_code.co_name)
""",
    """
import inspect
def leaf():
    return inspect.stack()
def mid():
    return leaf()
stack = mid()
print([(s.function, s.lineno, s.code_context, s.index)
       for s in stack[:3]])
print(stack[0].frame.f_code.co_name, stack[1].filename)
print([s.function for s in inspect.stack(0)[:1]],
      inspect.stack(0)[0].code_context)
fr = stack[0].frame
print([s.function for s in inspect.getouterframes(fr)[:3]])
info = inspect.getframeinfo(fr)
print(info.function, info.lineno, info.code_context, info.index)
""",
    """
import inspect, sys
def boom():
    raise ValueError('bang')
try:
    boom()
except ValueError as e:
    print([(s.function, s.lineno) for s in inspect.trace()])
    tb = e.__traceback__
    chain = []
    while tb is not None:
        chain.append((tb.tb_frame.f_code.co_name, tb.tb_lineno))
        tb = tb.tb_next
    print(chain)
    print(sys.exc_info()[0].__name__,
          sys.exc_info()[2].tb_frame.f_code.co_name)
    print([s.function for s in
           inspect.getinnerframes(e.__traceback__)])
print(inspect.trace())
""",
    """
import inspect
def gen(start):
    total = start
    print('gen stack', [s.function for s in inspect.stack()[:2]])
    yield total
    total += 1
    yield total
g = gen(10)
print(g.gi_frame.f_code.co_name, g.gi_frame.f_lineno,
      g.gi_frame.f_locals, g.gi_frame.f_back, g.gi_running)
print(next(g))
print(g.gi_frame.f_lineno, g.gi_frame.f_locals, g.gi_running)
print(next(g), g.gi_frame.f_locals)
try:
    next(g)
except StopIteration:
    pass
print(g.gi_frame, g.gi_code.co_name)
def inner_gen():
    print('inner stack', [s.function for s in inspect.stack()[:3]])
    yield 1
def outer_gen():
    yield from inner_gen()
print(list(outer_gen()))
""",
    """
import inspect
class C:
    fr = inspect.currentframe()
    print(fr.f_code.co_name, fr.f_back.f_code.co_name,
          fr.f_locals is not fr.f_globals)
    x = 5
    print(fr.f_locals['x'])
    fr.f_locals['y'] = 6
print(C.x, C.y, C.fr.f_locals['y'])
lam = lambda q: (inspect.currentframe().f_code.co_name,
                 inspect.currentframe().f_locals['q'],
                 inspect.currentframe().f_back.f_code.co_name)
print(lam(7))
def compfn():
    a = 10
    return [(inspect.currentframe().f_code.co_name,
             inspect.currentframe().f_locals.get('i'),
             inspect.currentframe().f_locals.get('a'))
            for i in range(2)]
print(compfn())
print([(inspect.currentframe().f_locals.get('i'),
        'i' in globals()) for i in range(2)])
gx = (inspect.currentframe().f_code.co_name for i in range(2))
print(gx.gi_frame.f_code.co_name, sorted(gx.gi_frame.f_locals))
print(list(gx), gx.gi_frame)
""",
    """
import inspect
value = 'global'
def f(a, b=2):
    value = 'local'
    fr = inspect.currentframe()
    fr.f_locals['value'] = 'written'
    fr.f_locals['brand_new'] = 99
    print(value, fr.f_locals['value'], fr.f_locals['brand_new'],
          fr.f_globals['value'], locals() is fr.f_locals)
    del fr.f_locals['a']
    print(fr.f_locals['a'])
    return fr
fr = f(1)
print(sorted(fr.f_locals), fr.f_locals['value'],
      fr.f_locals['brand_new'])
fr.clear()
print('cleared', fr.f_locals, fr.f_back.f_code.co_name)
mod_fr = inspect.currentframe()
print(mod_fr.f_locals is mod_fr.f_globals)
mod_fr.f_locals['made_by_frame'] = 123
print(made_by_frame)
def withargs(a, b=2, *c, d=4, **e):
    x = 5
    print(inspect.getargvalues(inspect.currentframe()))
withargs(1, 2, 3, d=4, z=9)
""",
    """
import inspect, sys
fr = inspect.currentframe()
print(fr.f_trace, fr.f_trace_lines, fr.f_trace_opcodes)
fr.f_trace_lines = False
fr.f_trace_opcodes = True
print(fr.f_trace_lines, fr.f_trace_opcodes)
try:
    fr.f_lineno = 1
except ValueError as e:
    print(type(e).__name__, e)
try:
    fr.f_code = None
except AttributeError as e:
    print(type(e).__name__, e)
try:
    fr.newattr = 1
except AttributeError as e:
    print(type(e).__name__, e)
try:
    fr.clear()
except RuntimeError as e:
    print(type(e).__name__, e)
print([name for name in dir(fr) if name.startswith('f_')])
print(sys.gettrace())
def tracer(frame, event, arg):
    return tracer
sys.settrace(tracer)
print(sys.gettrace() is tracer,
      inspect.currentframe().f_trace)
def probe():
    return inspect.currentframe().f_trace is tracer
print(probe())
sys.settrace(None)
print(sys.gettrace(), probe())
""",
    """
import asyncio, inspect
async def inner_async(x):
    print('async stack',
          [s.function for s in inspect.stack()[:2]])
    print('async locals', inspect.currentframe().f_locals)
    return x + 1
async def outer_async():
    return await inner_async(41)
print(asyncio.run(outer_async()))
async def agen():
    yield inspect.currentframe().f_code.co_name
    yield 2
async def use_agen():
    ag = agen()
    print('ag frame', ag.ag_frame.f_code.co_name,
          ag.ag_frame.f_lineno, ag.ag_running)
    print([item async for item in ag])
    print('ag done', ag.ag_frame, ag.ag_code.co_name)
asyncio.run(use_agen())
async def coro():
    return 5
c = coro()
print(c.cr_frame.f_code.co_name, c.cr_frame.f_locals, c.cr_running)
print(asyncio.run(c), c.cr_frame, c.cr_code.co_name)
""",
    """
import inspect
def outer():
    v = 42
    def inner():
        fr = inspect.currentframe()
        print(fr.f_code.co_name, sorted(fr.f_locals),
              fr.f_locals['v'],
              fr.f_code.co_freevars, fr.f_back.f_code.co_name)
        return v
    cv = inspect.getclosurevars(inner)
    print(cv.nonlocals, sorted(cv.globals), sorted(cv.builtins),
          sorted(cv.unbound))
    return inner
print(outer()())
def f(a, /, b, *c, d, **e):
    pass
code = f.__code__
print(code.co_name, code.co_varnames, code.co_argcount,
      code.co_posonlyargcount, code.co_kwonlyargcount,
      code.co_filename, code.co_firstlineno)
def g():
    return inspect.currentframe()
print(g().f_code is g.__code__, type(code).__name__,
      inspect.iscode(code))
try:
    code.co_name = 'x'
except AttributeError as e:
    print(type(e).__name__, e)
print(code.replace(co_name='h').co_name, code.co_name)
""",
    """
import inspect, sys, threading
def keyfn(x):
    print('key stack', [s.function for s in inspect.stack()[:2]])
    return -x
print(sorted([1, 2], key=keyfn))
frames = sys._current_frames()
print(threading.get_ident() in frames,
      frames[threading.get_ident()].f_code.co_name)
def worker():
    print('thread stack',
          [s.function for s in inspect.stack()[:1]])
t = threading.Thread(target=worker)
t.start(); t.join()
def rec(n):
    if n == 0:
        return [s.function for s in inspect.stack()[:5]]
    return rec(n - 1)
print(rec(3))
exec("print('exec frame', "
     "__import__('inspect').currentframe().f_code.co_name, "
     "__import__('inspect').currentframe().f_back.f_code.co_name)")
print(eval("__import__('inspect').currentframe().f_code.co_name"))
""",
    # traceback module (v0.36): format/extract/print over
    # interpreted frames only, chaining, groups, notes
    """
import traceback
print(repr(traceback.format_exc()))
def inner():
    raise ValueError('boom')
def mid():
    return inner()
def outer():
    try:
        mid()
    except ValueError:
        print(traceback.format_exc(), end='')
        print('limit1')
        print(traceback.format_exc(limit=1), end='')
        print('limit-1')
        print(traceback.format_exc(limit=-1), end='')
outer()
""",
    """
import traceback
try:
    try:
        raise KeyError('k')
    except KeyError:
        raise RuntimeError('top')
except RuntimeError:
    print(traceback.format_exc(), end='')
    print('no chain')
    print(traceback.format_exc(chain=False), end='')
try:
    raise RuntimeError('top') from KeyError('k')
except RuntimeError:
    print(traceback.format_exc(), end='')
try:
    try:
        raise KeyError('k')
    except KeyError:
        raise RuntimeError('top') from None
except RuntimeError:
    print(traceback.format_exc(), end='')
""",
    """
import traceback, sys, io
def inner():
    raise ValueError('boom')
def outer():
    try:
        inner()
    except ValueError as e:
        for f in traceback.extract_tb(sys.exc_info()[2]):
            print(f.filename, f.lineno, f.name, f.line, f.locals)
        print([f.name for f in traceback.extract_tb(e.__traceback__, limit=1)])
        print([f.name for f in traceback.extract_tb(e.__traceback__, limit=-1)])
        print(traceback.format_tb(e.__traceback__))
        buf = io.StringIO()
        traceback.print_tb(e.__traceback__, limit=-1, file=buf)
        print(repr(buf.getvalue()))
        buf = io.StringIO()
        traceback.print_exception(e, file=buf, chain=False)
        print(repr(buf.getvalue()))
        print(traceback.format_exception(type(e), e, e.__traceback__))
        print(traceback.format_exception_only(e))
        print(traceback.format_exception_only(type(e), e))
outer()
def a():
    return traceback.extract_stack()
def b():
    return a()
print([(f.name, f.lineno) for f in b()[-3:]])
def c():
    return traceback.extract_stack(limit=2)
def d():
    return c()
print([f.name for f in d()])
print(traceback.format_stack()[-1])
buf = io.StringIO()
old = sys.stderr
sys.stderr = buf
try:
    try:
        raise ValueError('redir')
    except ValueError:
        traceback.print_exc()
finally:
    sys.stderr = old
print(repr(buf.getvalue()))
""",
    """
import traceback, io
fs = traceback.FrameSummary('f.py', 3, 'func', line='x = 1')
print(fs, tuple(fs), fs[0], len(fs), fs == ('f.py', 3, 'func', 'x = 1'), fs.locals)
ss = traceback.StackSummary.from_list([fs, ('g.py', 1, '<module>', None)])
print(type(ss).__name__, len(ss), ss.format())
print(repr(ss.format_frame_summary(fs)))
print(traceback.format_list([('g.py', 1, '<module>', None)]))
print(isinstance(ss, list), isinstance(fs, traceback.FrameSummary))
buf = io.StringIO()
traceback.print_list([('g.py', 1, '<module>', None)], file=buf)
print(repr(buf.getvalue()))
print(traceback.format_tb(None), list(traceback.extract_tb(None)))
print(traceback.format_exception(None), traceback.format_exception_only(None))
""",
    """
import traceback, io
class MyErr(Exception):
    pass
try:
    raise MyErr('mine')
except MyErr as e:
    print(traceback.format_exc(), end='')
    te = traceback.TracebackException.from_exception(e)
    print(te.exc_type.__name__, str(te), [f.name for f in te.stack],
          te.__cause__, te.__context__, te.__suppress_context__, te.exceptions)
    print(list(te.format(chain=False)))
    print(list(te.format_exception_only()))
    buf = io.StringIO()
    te.print(file=buf)
    print(repr(buf.getvalue()))
e = ValueError('n')
e.add_note('first note')
e.add_note('multi\\nline')
print(''.join(traceback.format_exception_only(e)), end='')
m = MyErr('m')
m.add_note('note1')
print(m.__notes__)
print(''.join(traceback.format_exception_only(m)), end='')
print(traceback.format_exception_only(ValueError()))
print(traceback.format_exception_only(ValueError(1, 2)))
class BadStr(Exception):
    def __str__(self):
        raise RuntimeError('no')
print(traceback.format_exception_only(BadStr()))
for exc in (KeyboardInterrupt(), SystemExit(3), GeneratorExit()):
    print(traceback.format_exception_only(exc))
""",
    """
import traceback
try:
    raise ExceptionGroup('g', [ValueError('a'), TypeError('b')])
except ExceptionGroup:
    print(traceback.format_exc(), end='')
try:
    try:
        raise KeyError('k')
    except KeyError:
        raise ExceptionGroup('outer', [ValueError('a'),
                             ExceptionGroup('inner', [TypeError('b')])])
except ExceptionGroup as eg:
    print(traceback.format_exc(), end='')
    print(traceback.format_exc(chain=False), end='')
    te = traceback.TracebackException.from_exception(eg)
    print([str(x) for x in te.exceptions])
big = ExceptionGroup('big', [ValueError(str(i)) for i in range(5)])
te = traceback.TracebackException.from_exception(big, max_group_width=2)
print(''.join(te.format()), end='')
def inner():
    raise ExceptionGroup('g', [ValueError('a'), TypeError('b')])
def outer():
    try:
        inner()
    except* ValueError as eg:
        print(traceback.format_exc(), end='')
    except* TypeError as eg:
        print([f.name for f in traceback.extract_tb(eg.__traceback__)])
outer()
""",
    """
import traceback
e = SyntaxError('bad thing', ('f.py', 3, 5, '    x = = 1\\n'))
print(''.join(traceback.format_exception_only(e)), end='')
print(e.filename, e.lineno, e.offset, repr(e.text), e.msg)
try:
    raise SyntaxError('oops')
except SyntaxError:
    print(traceback.format_exc(), end='')
class MySyntax(SyntaxError):
    pass
print(traceback.format_exception_only(MySyntax('custom')))
try:
    raise ValueError('x')
except ValueError as ex:
    try:
        traceback.format_exception(ex, ex)
    except Exception as err:
        print(type(err).__name__, err)
    try:
        traceback.format_exception(42)
    except Exception as err:
        print(type(err).__name__, err)
    for lim in ('x', 1.5, -1.5):
        try:
            traceback.format_exception(ex, limit=lim)
        except Exception as err:
            print('limit', lim, type(err).__name__, err)
""",
    """
import traceback
def rec(n):
    if n == 0:
        raise ValueError('deep')
    return rec(n - 1)
try:
    rec(6)
except ValueError:
    print(traceback.format_exc(), end='')
def chain(e):
    tb = e.__traceback__
    out = []
    while tb:
        out.append((tb.tb_frame.f_code.co_name, tb.tb_lineno))
        tb = tb.tb_next
    return out
def inner():
    raise ValueError('x')
def outer():
    try:
        inner()
    except ValueError as e:
        print('caught', chain(e))
        return e
stored = outer()
print('stored', chain(stored))
def reraiser():
    raise stored
try:
    reraiser()
except ValueError as e:
    print('reraised', chain(e))
def selfcatch():
    try:
        raise KeyError('k')
    except KeyError as e:
        print('self', chain(e))
        raise
try:
    selfcatch()
except KeyError as e:
    print('bare', chain(e))
""",
    """
import traceback
counter = 1
try:
    print(countr)
except NameError as e:
    print('name attr', e.name)
    print(traceback.format_exc(), end='')
try:
    print(math)
except NameError:
    print(traceback.format_exc(), end='')
class C:
    value = 1
try:
    print(C().valu)
except AttributeError as e:
    print('attr name', e.name, type(e.obj).__name__)
    print(traceback.format_exc(), end='')
class D:
    value = 2
    def method(self):
        return self.valu
try:
    D().method()
except AttributeError:
    print(traceback.format_exc(), end='')
""",
    """
import traceback, sys, asyncio
def gen():
    yield 1
    raise RuntimeError('g')
g = gen()
print(next(g))
try:
    next(g)
except RuntimeError:
    print(traceback.format_exc(), end='')
async def boom():
    raise ValueError('a')
async def main():
    try:
        await boom()
    except ValueError:
        print(traceback.format_exc(), end='')
    task = asyncio.create_task(boom())
    try:
        await task
    except ValueError:
        print(traceback.format_exc(), end='')
asyncio.run(main())
def withlocals():
    x = 42
    y = 'hi'
    return traceback.StackSummary.extract(
        traceback.walk_stack(sys._getframe()),
        limit=1, capture_locals=True)
wl = withlocals()
print(wl[-1].name, wl[-1].locals)
print(wl.format())
class CM:
    def __enter__(self):
        return self
    def __exit__(self, exc_type, exc, tb):
        print('exit tb', exc_type.__name__,
              [(f.name, f.lineno) for f in traceback.extract_tb(tb)])
        return True
def inner():
    raise ValueError('cm')
with CM():
    inner()
print('after cm')
""",
    """
import sys
events = []
def local(fr, ev, arg):
    events.append(('L', fr.f_code.co_name, ev, fr.f_lineno,
                   arg[0].__name__ if ev == 'exception' else arg))
    return local
def glob(fr, ev, arg):
    events.append(('G', fr.f_code.co_name, ev, fr.f_lineno, arg))
    return local
def f(x):
    y = x + 1
    if y > 1:
        y += 10
    for i in range(2):
        y += i
    while y < 20:
        y += 5
    return y
sys.settrace(glob)
print(f(1))
sys.settrace(None)
for e in events:
    print(e)
""",
    """
import sys
events = []
def glob(fr, ev, arg):
    events.append((fr.f_code.co_name, ev, fr.f_lineno,
                   arg[0].__name__ if ev == 'exception' else arg))
    return glob
def inner():
    raise ValueError('boom')
def outer():
    try:
        inner()
    except ValueError:
        x = 2
    return x
def uncaught():
    y = 1
    raise KeyError('k')
sys.settrace(glob)
print(outer())
try:
    uncaught()
except KeyError:
    print('caught outside')
sys.settrace(None)
for e in events:
    print(e)
""",
    """
import sys
events = []
def local(fr, ev, arg):
    events.append(('L', fr.f_code.co_name, ev, fr.f_lineno))
    return None
def glob(fr, ev, arg):
    events.append(('G', fr.f_code.co_name, ev, fr.f_lineno))
    return local
def inner():
    return 5
def outer():
    a = inner()
    b = 2
    return a + b
sys.settrace(glob)
print(outer())
sys.settrace(None)
print(events)
""",
    """
import sys
events = []
def glob(fr, ev, arg):
    if fr.f_code.co_name == 'gen':
        events.append((ev, fr.f_lineno,
                       arg[0].__name__ if ev == 'exception'
                       else arg))
    return glob
def gen():
    try:
        yield 1
    except ValueError:
        yield 2
    finally:
        x = 3
    return 9
sys.settrace(glob)
g = gen()
print(next(g))
print(g.throw(ValueError))
try:
    next(g)
except StopIteration as e:
    print('stop', e.value)
g = gen()
print(next(g))
g.close()
sys.settrace(None)
print(events)
""",
    """
import sys
events = []
def glob(fr, ev, arg):
    events.append((fr.f_code.co_name, ev, fr.f_lineno))
    if ev == 'call':
        fr.f_trace_lines = False
    return glob
def inner():
    return 5
def outer():
    a = inner()
    return a + 1
sys.settrace(glob)
print(outer())
sys.settrace(None)
print(events)
events.clear()
def glob2(fr, ev, arg):
    events.append((fr.f_code.co_name, ev, fr.f_lineno))
    return glob2
def stopper():
    a = 1
    sys.settrace(None)
    b = inner()
    return a + b
sys.settrace(glob2)
print(stopper(), sys.gettrace())
print(events)
""",
    """
import sys
events = []
def myloc(fr, ev, arg):
    events.append(('M', fr.f_code.co_name, ev, fr.f_lineno, arg))
    return myloc
def glob(fr, ev, arg):
    events.append(('G', fr.f_code.co_name, ev, fr.f_lineno))
    return None
def inner():
    return 5
def selftrace():
    sys._getframe().f_trace = myloc
    x = 1
    y = inner()
    return x + y
sys.settrace(glob)
print(selftrace())
sys.settrace(None)
print(events)
""",
    """
import sys
events = []
def prof(fr, ev, arg):
    events.append((fr.f_code.co_name, ev,
                   getattr(arg, '__name__', arg)))
def pf(x):
    y = len([1, 2])
    try:
        len(1)
    except TypeError:
        pass
    s = 'a,b'.split(',')
    return y
def pgen():
    yield len([1])
    return 2
sys.setprofile(prof)
print(pf(1))
g = pgen()
print(next(g))
try:
    next(g)
except StopIteration as e:
    print('stop', e.value)
sys.setprofile(None)
for e in events:
    if e[0] in ('pf', 'pgen'):
        print(e)
""",
    """
import sys
events = []
def glob(fr, ev, arg):
    events.append((fr.f_code.co_name, ev, fr.f_lineno, arg))
    return glob
def make():
    class C:
        a = 1
        b = a + 1
    fn = lambda q: q + 1
    return C.b + fn(3) + eval('10 + 2')
sys.settrace(glob)
print(make())
sys.settrace(None)
for e in events:
    print(e)
""",
    """
import sys
events = []
def glob(fr, ev, arg):
    events.append((fr.f_code.co_name, ev, fr.f_lineno, arg))
    return glob
def comp():
    return [i * i for i in range(2)]
def genexp():
    g = (i * i for i in range(2))
    return list(g)
sys.settrace(glob)
print(comp())
print(genexp())
sys.settrace(None)
for e in events:
    print(e)
""",
    """
import sys, threading
events = []
def glob(fr, ev, arg):
    if fr.f_code.co_name in ('worker', 'inner'):
        events.append((fr.f_code.co_name, ev, fr.f_lineno, arg))
    return glob
def inner():
    return 5
def worker():
    return inner()
threading.settrace(glob)
t = threading.Thread(target=worker)
t.start()
t.join()
threading.settrace(None)
print(events)
print(threading.gettrace())
""",
    """
import sys
def bad(fr, ev, arg):
    raise RuntimeError('tracer boom')
def gg():
    return 1
sys.settrace(bad)
try:
    print(gg())
except RuntimeError as e:
    print('raised', e, sys.gettrace())
print(sys.getprofile())
""",
    # PEP 604 unions (X | Y) and typing recognition
    """
import types, typing
u = int | str
print(u, type(u), isinstance(u, types.UnionType), u.__args__)
print(isinstance(1, u), isinstance('a', u), isinstance(1.5, u))
print(issubclass(bool, u), issubclass(float, u))
print((int | str) == (str | int), hash(int | str) == hash(str | int))
print(int | int, (int | str) | float, int | (str | float))
print(int | None, None | int, (int | None).__args__)
print(typing.get_origin(u), typing.get_args(u))
print(typing.Union[int, str] == u, hash(typing.Union[int, str]) == hash(u))
print(isinstance(None, int | None), isinstance(1, (str, int | float)))
u2 = int
u2 |= str
print(u2)
""",
    """
import typing
class C: pass
class D(C): pass
print(C | int, (C | int).__args__)
print(isinstance(C(), C | int), isinstance(1, C | int),
      isinstance(1.5, C | int))
print(issubclass(D, C | int), issubclass(int, C | str))
def f(x: int | str, y: C | None) -> bool:
    return True
print(f.__annotations__)
print(typing.get_type_hints(f))
print(typing.get_origin(C | int), typing.get_args(C | int))
print((C | int) == (int | C), hash(C | int) == hash(int | C))
""",
    """
import typing
class C: pass
class G[T]: pass
type Alias = int
type GA[T] = list[T]
print(list[int] | str, (list[int] | str).__args__)
print(Alias | str, str | Alias, GA[int] | str)
print(G[int] | str)
print(typing.get_origin(G[int]), typing.get_args(G[int]))
print(typing.get_origin(GA[int]), typing.get_args(GA[int]))
print(typing.get_origin(Alias), typing.get_args(Alias))
print(typing.get_origin(list[C]), typing.get_args(list[C]))
try:
    print(isinstance(C(), C | list[int]))
except TypeError as e:
    print(type(e).__name__, e)
print(isinstance(1, int | list[int]))
""",
    """
import typing
class C: pass
print(typing.Union[C, int], typing.get_args(typing.Union[C, int]))
print(typing.Optional[C], typing.get_origin(typing.Optional[C]))
print(isinstance(C(), typing.Union[C, int]),
      isinstance(None, typing.Optional[C]))
print(typing.Union[C, int] == (C | int),
      hash(typing.Union[C, int]) == hash(C | int))
print(typing.Union[C], typing.Union[int, str] == (int | str))
print(issubclass(bool, typing.Union[int, str]))
try:
    print(typing.Optional[C, int])
except TypeError as e:
    print(type(e).__name__, e)
""",
    """
import typing
class C: pass
T = typing.TypeVar('T')
print(T | int, int | T, T | C)
def f[T](x: T | int) -> T | str:
    return x
print(f.__annotations__)
print(isinstance(f.__type_params__[0], typing.TypeVar))
type Alias = int
print(isinstance(Alias, typing.TypeAliasType), type(Alias))
print(typing.get_origin(T), typing.get_args(T))
try:
    print(isinstance(1, T | int))
except TypeError as e:
    print(type(e).__name__, e)
""",
    """
import typing
class C: pass
print(typing.Any | int, typing.Any | C, C | typing.Any)
print(typing.Optional[int] | C, C | typing.Optional[int])
print(typing.Annotated[int, 5] | C)
print(typing.Literal[1] | C, typing.Never | C)
print(isinstance(1, typing.Optional[int] | str))
try:
    print(isinstance(1, typing.Any | int))
except TypeError as e:
    print(type(e).__name__, e)
try:
    print(C | typing.ClassVar[int])
except TypeError as e:
    print(type(e).__name__, e)
""",
    """
class C: pass
for make in (lambda: C | 1, lambda: 1 | C, lambda: None | None,
             lambda: (C | int)(), lambda: (C | int)[int],
             lambda: isinstance(1, 5), lambda: issubclass(C | int, object),
             lambda: issubclass(5, int), lambda: isinstance([], list[int] | str)):
    try:
        print(make())
    except TypeError as e:
        print(type(e).__name__, e)
u = C | int
try:
    u.__args__ = (int,)
except AttributeError as e:
    print(type(e).__name__, e)
try:
    u.x = 1
except AttributeError as e:
    print(type(e).__name__, e)
print([a for a in dir(u) if not a.startswith('_')])
""",
    """
class M(type):
    def __or__(cls, other):
        return 'meta-or'
    def __ror__(cls, other):
        return 'meta-ror'
class C(metaclass=M):
    pass
print(C | int, int | C)
class D:
    def __ror__(self, other):
        return 'inst-ror'
print(int | D())
class E:
    def __or__(self, other):
        return 'inst-or'
print(E() | int)
u = C
print(u)
""",
    """
try:
    try:
        raise ValueError('x')
    except (ValueError | TypeError):
        print('no')
except BaseException as e:
    print(type(e).__name__, e)
try:
    try:
        raise ValueError('x')
    except (ValueError, TypeError | KeyError):
        print('no')
except BaseException as e:
    print(type(e).__name__, e)
def f():
    try:
        raise ValueError('x')
    except int:
        print('no')
try:
    f()
except BaseException as e:
    print(type(e).__name__, e)
try:
    raise ValueError('x')
except (TypeError, ValueError):
    print('caught')
""",
    """
import copy, pickle
class C: pass
print(copy.copy(C | int), copy.deepcopy(C | int))
print(pickle.loads(pickle.dumps(int | str)))
print(pickle.loads(pickle.dumps(C | int)))
print(pickle.loads(pickle.dumps(C | int)) == (C | int))
print(pickle.loads(pickle.dumps(int)))
""",
    """
import typing
class C: pass
T = typing.TypeVar('T')
print((list[T] | C).__parameters__)
print(typing.get_origin(C | int), typing.get_args(C | int))
print(typing.get_origin(typing.Union[C, int]))
import collections.abc as abc
print(isinstance([], abc.Sequence | int),
      issubclass(list, abc.Sequence | int))
class G[T]: pass
print([a for a in dir(G[int]) if not a.startswith('_')])
print(type(G[int]), type(C | int), type(typing.Union[C, int]))
""",
    # typing constructs with interpreted members
    """
import typing
class C: pass
print(typing.Annotated[C, 5], typing.Annotated[typing.Annotated[C, 1], 2])
print(typing.Annotated[C, 1, 2].__metadata__, typing.Annotated[C, 5].__origin__)
print(typing.get_origin(typing.Annotated[C, 5]),
      typing.get_args(typing.Annotated[C, 5]))
print(typing.Annotated[typing.List[C], 5])
print(typing.Optional[typing.Annotated[C, 5]])
print(typing.Union[typing.Annotated[C, 5], int])
print(type(typing.Annotated[C, 5]))
""",
    """
import typing
class C: pass
print(typing.Callable[[C], int], typing.Callable[..., C])
print(typing.Callable[[C], int].__args__,
      typing.get_args(typing.Callable[[C], int]))
print(typing.get_origin(typing.Callable[[C], int]),
      typing.get_args(typing.Callable[..., C]))
print(typing.Concatenate[C, ...],
      typing.Callable[typing.Concatenate[C, ...], int])
import collections.abc as abc
print(abc.Callable[[C], int], typing.get_args(abc.Callable[[C], int]))
print(type(typing.Callable[[C], int]), type(abc.Callable[[C], int]))
""",
    """
import typing
class C: pass
print(typing.List[C], typing.Dict[str, C], typing.Set[C],
      typing.FrozenSet[C], typing.Tuple[C, ...], typing.Type[C])
print(typing.Sequence[C], typing.Mapping[str, C], typing.Iterable[C])
print(typing.DefaultDict[str, C], typing.Counter[C], typing.Deque[C])
print(typing.ChainMap[str, C], typing.OrderedDict[str, C])
print(typing.Pattern[C], typing.Match[C], typing.IO[C])
print(typing.AsyncIterator[C], typing.Awaitable[C],
      typing.Coroutine[C, int, str], typing.Generator[C, int, str])
print(typing.AsyncGenerator[C, int], typing.ContextManager[C])
print(typing.get_origin(typing.List[C]), typing.get_args(typing.Dict[str, C]))
print(typing.List[C].__origin__, typing.List[C].__args__)
""",
    """
import typing
class C: pass
print(typing.ClassVar[C], typing.Final[C], typing.Required[C],
      typing.NotRequired[C], typing.TypeGuard[C])
print(typing.Unpack[tuple[C, ...]], typing.Literal[C],
      typing.Literal[1, 'a', None])
print(typing.get_origin(typing.ClassVar[C]),
      typing.get_args(typing.Unpack[tuple[C, ...]]))
print(type(typing.ClassVar[C]), type(typing.Literal[C]),
      type(typing.Unpack[tuple[C, ...]]),
      type(typing.Concatenate[C, ...]))
T = typing.TypeVar('T')
print(typing.List[T].__parameters__,
      typing.Dict[str, typing.List[T]].__parameters__,
      typing.Annotated[T, 5].__parameters__)
""",
    """
from typing import Annotated, List, Callable, Optional, ClassVar
class C: pass
def f():
    return Annotated[C, 5], List[C], Callable[[C], int], \\
        Optional[Annotated[C, 5]]
print(f())
class K:
    a: Annotated[C, 5]
    b: ClassVar[List[C]]
print(K.__annotations__)
import typing
print(typing.get_type_hints(K), typing.get_type_hints(K, include_extras=True))
def g(x: Annotated[C, 5], y: List[C]) -> Optional[Annotated[C, 5]]:
    pass
print(typing.get_type_hints(g))
print(typing.get_type_hints(g, include_extras=True))
""",
    """
import typing
class C: pass
print(typing.List[C] == typing.List[C], typing.List[C] == list[C])
print(hash(typing.List[C]) == hash(typing.List[C]))
print(typing.Annotated[C, 5] == typing.Annotated[C, 5],
      typing.Annotated[C, 5] == typing.Annotated[C, 6])
print(typing.Callable[[C], int] == typing.Callable[[C], int])
print(typing.Annotated[C, 5] | int, int | typing.List[C])
print(typing.List[int], typing.Annotated[int, 5],
      type(typing.List[int]))
T = typing.TypeVar('T')
class G(typing.Generic[T]): pass
print(G.__orig_bases__, G[int], typing.Any)
""",
    """
import typing
class C: pass
for make in (lambda: typing.Annotated[C], lambda: typing.Callable[C],
             lambda: typing.Callable[[C]], lambda: typing.List[C, int],
             lambda: typing.Dict[C], lambda: typing.ClassVar[C, int],
             lambda: typing.Final[()], lambda: typing.Required[C, int],
             lambda: typing.Unpack[C, int],
             lambda: typing.Concatenate[C],
             lambda: typing.TypeGuard[C, int],
             lambda: typing.Sequence[C, int],
             lambda: typing.IO[C, int], lambda: typing.List[C][int],
             lambda: isinstance(1, typing.List[C]),
             lambda: issubclass(C, typing.List[C]),
             lambda: typing.ClassVar[C] | int,
             lambda: int | typing.Final[C],
             lambda: typing.Union[typing.ClassVar[C], int],
             lambda: typing.List[typing.ClassVar[C]],
             lambda: typing.Generic[C]):
    try:
        print(make())
    except TypeError as e:
        print(type(e).__name__, e)
""",
    """
import copy, pickle, typing
class C: pass
for v in (typing.Annotated[C, 5], typing.Callable[[C], int],
          typing.List[C], typing.ClassVar[C],
          typing.Optional[typing.Annotated[C, 5]]):
    print(copy.copy(v), copy.deepcopy(v),
          pickle.loads(pickle.dumps(v)),
          pickle.loads(pickle.dumps(v)) == v)
""",
    """
import typing
class C: pass
class MyList(typing.List[C]): pass
print(MyList.__mro__, MyList.__bases__, MyList.__orig_bases__, MyList([1]))
class MySeq(typing.Sequence[C]): pass
print(MySeq.__mro__, MySeq.__orig_bases__)
class MyAnn(typing.Annotated[C, 5]): pass
print(MyAnn.__mro__, MyAnn.__orig_bases__)
print(MyList[int])
""",
    """
import typing
def f[T](x: typing.Annotated[T, 5]) -> typing.List[T]: pass
T = f.__type_params__[0]
print(typing.Generic[T], typing.List[T], typing.Annotated[T, 5],
      typing.Callable[[T], T])
print(typing.Generic[T].__parameters__)
class G[T](typing.List[T]): pass
print(G.__bases__, G.__orig_bases__, G.__parameters__, G[int])
def h[**P](x: typing.Callable[P, int]): pass
P = h.__type_params__[0]
print(typing.Callable[P, int], typing.Concatenate[int, P])
def i[*Ts](x: typing.Unpack[Ts]): pass
Ts = i.__type_params__[0]
print(typing.Unpack[Ts], typing.Generic[typing.Unpack[Ts]])
""",
    """
from __future__ import annotations
import typing
class C: pass
def f(x: typing.Annotated[C, 5],
      y: typing.List[C]) -> typing.Optional[typing.Annotated[C, 5]]:
    pass
print(f.__annotations__)
print(typing.get_type_hints(f))
print(typing.get_type_hints(f, include_extras=True))
""",
    """
import inspect, typing
class C: pass
def f(x: typing.Annotated[C, 5],
      y: typing.List[C] = None) -> typing.Optional[C]: pass
print(inspect.signature(f))
print(isinstance(typing.List[C], typing._GenericAlias),
      isinstance(typing.Annotated[C, 5], typing._AnnotatedAlias))
print([a for a in dir(typing.List[C]) if not a.startswith('_')])
print([a for a in dir(typing.Annotated[C, 5])
       if not a.startswith('_')])
print(typing.List[C].copy_with((int,)),
      typing.Annotated[C, 5].copy_with((int,)),
      typing.Callable[[C], int].copy_with((str, int)))
print(typing.Union[C, int].__origin__)
""",
    """
import enum, typing
class C: pass
class Color(enum.Enum):
    RED = 1
print(typing.Literal[Color.RED], typing.Annotated[C, Color.RED])
print(typing.Annotated[int, C], typing.List[None],
      typing.Callable[[None], C], typing.Tuple[()])
print(list[typing.Annotated[C, 5]], tuple[C, ...], dict[str, C])
print(typing.get_type_hints(
    lambda x: x) if False else typing.List[typing.Annotated[C, 5]])
def f(x: typing.List[typing.Annotated[C, 5]],
      y: typing.Callable[[typing.Annotated[C, 5]],
                         typing.Annotated[C, 6]]): pass
print(typing.get_type_hints(f))
print(typing.get_type_hints(f, include_extras=True))
""",
    """
import typing
from typing import TypedDict, Required, NotRequired
class C: pass
class TD(TypedDict):
    a: int
    b: C
    c: NotRequired[str]
print(TD, type(TD), TD.__annotations__)
print(sorted(TD.__required_keys__), sorted(TD.__optional_keys__),
      TD.__total__, TD.__bases__, TD.__mro__)
print(TD(a=1), TD({'a': 1, 'extra': 2}), TD([('a', 3)]), TD())
print(type(TD(a=1)), typing.is_typeddict(TD),
      typing.is_typeddict(dict), typing.is_typeddict(TD(a=1)))
print(typing.get_type_hints(TD))
print(typing.get_type_hints(TD, include_extras=True))
for make in (lambda: isinstance({}, TD),
             lambda: issubclass(dict, TD),
             lambda: TD(1, 2),
             lambda: isinstance({}, (int, TD))):
    try:
        print(make())
    except TypeError as e:
        print(type(e).__name__, e)
""",
    """
from typing import TypedDict, Required, NotRequired, Annotated
class C: pass
class Base(TypedDict):
    a: int
    b: C
class Child(Base, total=False):
    c: str
    d: Required[float]
    e: Annotated[Required[C], 5]
print(Child.__annotations__)
print(sorted(Child.__required_keys__),
      sorted(Child.__optional_keys__), Child.__total__)
class Opt(TypedDict, total=False):
    p: int
class Req(Opt):
    q: str
print(sorted(Req.__required_keys__), sorted(Req.__optional_keys__),
      Req.__total__)
class A(TypedDict):
    a: int
class B(TypedDict, total=False):
    b: str
class AB(A, B):
    c: float
print(sorted(AB.__required_keys__), sorted(AB.__optional_keys__),
      AB.__bases__)
class Override(A, total=False):
    a: str
print(Override.__annotations__, sorted(Override.__required_keys__),
      sorted(Override.__optional_keys__))
""",
    """
import typing
from typing import TypedDict, Required, NotRequired
class C: pass
TD = TypedDict('TD', {'a': int, 'b': C}, total=False)
print(TD, TD.__annotations__, sorted(TD.__required_keys__),
      sorted(TD.__optional_keys__), TD(a=1), type(TD()))
class Child(TD):
    c: Required[str]
print(Child.__annotations__, sorted(Child.__required_keys__),
      sorted(Child.__optional_keys__), Child(c='x'),
      typing.is_typeddict(Child))
for make in (lambda: TypedDict('X', {'a': int}, a=str),
             lambda: TypedDict(123, {}),
             lambda: TypedDict('X', {'a': typing.ClassVar[int]})):
    try:
        print(make())
    except TypeError as e:
        print(type(e).__name__, e)
try:
    class Bad(TypedDict):
        a: typing.ClassVar[int]
except TypeError as e:
    print(type(e).__name__, e)
try:
    class Bad2(TypedDict, dict):
        a: int
except TypeError as e:
    print(type(e).__name__, e)
try:
    class Bad3(TypedDict, foo=1):
        a: int
except TypeError as e:
    print(type(e).__name__, e)
""",
    """
from typing import TypedDict, Generic, TypeVar
class C: pass
T = TypeVar('T')
class GTD(TypedDict, Generic[T]):
    v: T
print(GTD, GTD.__bases__, GTD.__mro__, GTD.__parameters__)
print(GTD[int], type(GTD[int]), GTD[int].__origin__,
      GTD[int].__args__, GTD[int](v=1), GTD[C](v=2))
class Sub(GTD[int]):
    w: str
print(Sub.__annotations__, sorted(Sub.__required_keys__),
      Sub.__bases__, Sub(v=1, w='x'))
class TD(TypedDict):
    a: int
print(TD[int], type(TD[int]), TD[int](a=1))
for make in (lambda: isinstance({}, GTD),
             lambda: isinstance({}, GTD[int]),
             lambda: GTD[int, str]):
    try:
        print(make())
    except TypeError as e:
        print(type(e).__name__, e)
""",
    """
from __future__ import annotations
import typing
from typing import TypedDict, Required
class C: pass
class TD(TypedDict):
    a: C
    b: Required[C]
print(TD.__annotations__, sorted(TD.__required_keys__))
print(typing.get_type_hints(TD))
print(typing.get_type_hints(TD, include_extras=True))
class TD2(TypedDict):
    a: 'int'
print(TD2.__annotations__, typing.get_type_hints(TD2))
""",
    """
import copy, pickle, typing
from typing import TypedDict, NotRequired
class C: pass
class TD(TypedDict):
    a: C
    b: NotRequired[int]
print(copy.copy(TD), copy.deepcopy(TD))
print(pickle.loads(pickle.dumps(TD)))
print(sorted(pickle.loads(pickle.dumps(TD(a=1))).keys()))
X = type('X', (TD,), {'__annotations__': {'z': int},
                       '__module__': '__main__'})
print(X, X.__annotations__, sorted(X.__required_keys__),
      sorted(X.__optional_keys__), X(z=1), typing.is_typeddict(X))
class WithMethod(TypedDict):
    a: int
    x = 5
    def f(self):
        return 1
print(WithMethod.__annotations__, WithMethod.x, WithMethod(a=1))
class Sub(WithMethod):
    b: str
print(hasattr(Sub, 'f'), hasattr(Sub, 'x'), Sub.__annotations__)
""",
    """
from typing import Protocol, runtime_checkable
class P(Protocol):
    x: int
    def m(self) -> int: ...
class Impl:
    x = 1
    def m(self):
        return 2
for make in (lambda: isinstance(Impl(), P),
             lambda: issubclass(Impl, P),
             lambda: P()):
    try:
        print(make())
    except TypeError as e:
        print(type(e).__name__, e)
@runtime_checkable
class RP(Protocol):
    x: int
    def m(self) -> int: ...
print(isinstance(Impl(), RP), isinstance(object(), RP),
      sorted(RP.__protocol_attrs__),
      sorted(RP.__non_callable_proto_members__))
class NoX:
    def m(self):
        return 1
class Sub(Impl):
    pass
print(isinstance(NoX(), RP), isinstance(Sub(), RP))
try:
    print(issubclass(Impl, RP))
except TypeError as e:
    print(type(e).__name__, e)
""",
    """
from typing import Protocol, runtime_checkable
@runtime_checkable
class RP(Protocol):
    def m(self): ...
    def n(self): ...
class Both:
    def m(self): pass
    def n(self): pass
class OnlyM:
    def m(self): pass
class NoneM:
    m = None
    n = None
class Dyn:
    def __getattr__(self, name):
        return lambda: 1
print(isinstance(Both(), RP), isinstance(OnlyM(), RP),
      isinstance(NoneM(), RP), isinstance(Dyn(), RP))
print(issubclass(Both, RP), issubclass(OnlyM, RP),
      issubclass(NoneM, RP), issubclass(Both, Protocol))
class Impl(RP):
    m = None
    def n(self): pass
print(isinstance(Impl(), RP), issubclass(Impl, RP),
      Impl._is_protocol)
print(isinstance(Both(), (int, RP)), isinstance(Both(), RP | int),
      isinstance(1, RP | int))
match Both():
    case RP():
        print('match rp')
    case _:
        print('no match')
""",
    """
from typing import Protocol, runtime_checkable
class C: pass
@runtime_checkable
class RP(Protocol):
    def m(self): ...
class SubP(RP, Protocol):
    x: C
    def n(self): ...
print(sorted(SubP.__protocol_attrs__), SubP._is_runtime_protocol)
class Impl:
    x = C()
    def m(self): pass
    def n(self): pass
class Partial:
    def m(self): pass
    def n(self): pass
print(isinstance(Impl(), SubP), isinstance(Partial(), SubP))
@runtime_checkable
class DP(Protocol):
    x: int
class HasX:
    def __init__(self):
        self.x = 3
class NoneX:
    x = None
print(isinstance(HasX(), DP), isinstance(NoneX(), DP),
      isinstance(object(), DP))
@runtime_checkable
class Empty(Protocol):
    pass
print(isinstance(object(), Empty), issubclass(int, Empty))
try:
    @runtime_checkable
    class Plain:
        pass
except TypeError as e:
    print(type(e).__name__, e)
try:
    class Bad(dict, Protocol):
        pass
except TypeError as e:
    print(type(e).__name__, e)
""",
    """
from typing import Protocol, runtime_checkable, Generic, TypeVar
T = TypeVar('T')
@runtime_checkable
class GP(Protocol[T]):
    def get(self) -> T: ...
class Impl:
    def get(self):
        return 1
print(isinstance(Impl(), GP), issubclass(Impl, GP),
      sorted(GP.__protocol_attrs__))
try:
    print(isinstance(Impl(), GP[int]))
except TypeError as e:
    print(type(e).__name__, e)
class ImplGP(GP[int]):
    def get(self):
        return 2
print(isinstance(ImplGP(), GP), ImplGP().get(), ImplGP.__mro__)
@runtime_checkable
class PP[T](Protocol):
    def get(self) -> T: ...
print(PP.__parameters__, isinstance(Impl(), PP))
import io
@runtime_checkable
class Reader(Protocol):
    def read(self): ...
print(isinstance(io.StringIO(), Reader),
      issubclass(io.StringIO, Reader))
@runtime_checkable
class Appender(Protocol):
    def append(self, item): ...
class MyList(list):
    pass
print(isinstance(MyList(), Appender),
      issubclass(MyList, Appender))
""",
    """
from typing import Protocol, runtime_checkable
class C: pass
@runtime_checkable
class CMP(Protocol):
    @classmethod
    def make(cls): ...
    @property
    def val(self): ...
print(sorted(CMP.__protocol_attrs__),
      sorted(CMP.__non_callable_proto_members__))
class Impl:
    @classmethod
    def make(cls):
        return 1
    @property
    def val(self):
        return 2
print(isinstance(Impl(), CMP), isinstance(Impl, CMP))
@runtime_checkable
class SizedP(Protocol):
    def __len__(self): ...
class MyLen:
    def __len__(self):
        return 3
print(isinstance(MyLen(), SizedP), issubclass(MyLen, SizedP),
      isinstance([1], SizedP))
import typing
class P2(Protocol):
    x: C
    def m(self, a: C) -> C: ...
print(typing.get_type_hints(P2), P2._is_protocol,
      typing.get_origin(P2), typing.get_args(P2))
print(runtime_checkable(CMP) is CMP)
""",
    """
from typing import TypedDict, Protocol, runtime_checkable
class C: pass
class TD(TypedDict):
    a: C
@runtime_checkable
class RP(Protocol):
    def m(self): ...
class Impl:
    def m(self): pass
print(isinstance(Impl(), RP | int), isinstance(1, int | TD))
for make in (lambda: isinstance({}, TD | int),
             lambda: issubclass(Impl, TD),
             lambda: issubclass(TD, RP)):
    try:
        print(make())
    except TypeError as e:
        print(type(e).__name__, e)
print(issubclass(TD, dict), issubclass(RP, Protocol),
      isinstance(RP, Protocol))
match {'a': 1}:
    case dict() as d:
        print('match dict', d)
try:
    match {}:
        case TD():
            print('match td')
except TypeError as e:
    print(type(e).__name__, e)
""",
    # functools singledispatch / singledispatchmethod /
    # total_ordering (the host module cannot see interpreted
    # classes, so these are implemented in Pyroboros itself)
    """
from functools import singledispatch
@singledispatch
def f(x):
    "docf"
    return "base"
@f.register
def _(x: int):
    return "int"
class C: pass
class D(C): pass
@f.register(C)
def _(x):
    return "C"
print(f(1), f(True), f("s"), f(C()), f(D()),
      f.dispatch(D).__name__, list(f.registry),
      int in f.registry, object in f.registry,
      f.registry[int].__name__, f.registry.get(str),
      f.__name__, f.__doc__, f.__wrapped__.__name__,
      type(f.registry).__name__)
@f.register(int | str)
def _(x):
    return "union"
print(f(1), f("s"), list(f.registry))
@f.register(object)
def _(x):
    return "obj"
print(f(1.5), f(1))
""",
    """
from functools import singledispatch
from typing import Union, Optional
@singledispatch
def f(x): return "base"
@f.register
def _(x: Union[bytes, bytearray]): return "byteslike"
@f.register
def _(x: Optional[complex]): return "maybe complex"
print(f(b"x"), f(bytearray(b"x")), f(1j), f(None), f(1))
for make in (lambda: f(), lambda: f.register(5, lambda x: 1),
             lambda: f.dispatch(5), lambda: f.dispatch(int | str),
             lambda: f.dispatch(list[int]).__name__):
    try:
        print(make())
    except Exception as e:
        print(type(e).__name__, e)
try:
    @f.register
    def _(x: list[int]): return "bad"
except Exception as e:
    print(type(e).__name__, e)
try:
    @f.register
    def _(x: Union[int, list[int]]): return "bad"
except Exception as e:
    print(type(e).__name__, e)
""",
    """
from functools import singledispatch
import abc
import collections.abc as cabc
@singledispatch
def g(x): return "base"
@g.register(cabc.Mapping)
def _(x): return "mapping"
@g.register(cabc.Iterable)
def _(x): return "iterable"
print(g({}), g([1]), g(5))
class MyMap(cabc.Mapping):
    def __getitem__(self, k): raise KeyError(k)
    def __iter__(self): return iter([])
    def __len__(self): return 0
print(g(MyMap()))
class A(abc.ABC): pass
class B(abc.ABC): pass
class E: pass
A.register(E)
B.register(E)
@singledispatch
def h(x): return "base"
@h.register(A)
def _(x): return "A"
@h.register(B)
def _(x): return "B"
try:
    print(h(E()))
except RuntimeError as e:
    print(type(e).__name__, e)
@h.register(E)
def _(x): return "E"
print(h(E()))
class Animal: pass
class Dog(Animal): pass
class Pet(abc.ABC): pass
Pet.register(Dog)
@singledispatch
def k(x): return "base"
@k.register(Animal)
def _(x): return "animal"
@k.register(Pet)
def _(x): return "pet"
print(k(Dog()), k(Animal()))
""",
    """
from functools import singledispatchmethod
class S:
    @singledispatchmethod
    def m(self, x): return ("base", type(self).__name__)
    @m.register
    def _(self, x: int): return ("int", type(self).__name__)
    @m.register(str)
    def _(self, x): return ("str", type(self).__name__)
    @singledispatchmethod
    @classmethod
    def cm(cls, x): return ("base", cls.__name__)
    @cm.register
    @classmethod
    def _(cls, x: int): return ("int", cls.__name__)
    @singledispatchmethod
    @staticmethod
    def sm(x): return "base"
    @sm.register(int)
    @staticmethod
    def _(x): return "int"
print(S().m(1), S().m("s"), S().m(1.5), S.m(S(), 1),
      S.cm(1), S.cm("s"), S().cm(1), S.sm(1), S.sm("s"),
      S().m.__name__)
class Sub(S): pass
print(Sub().m(1), Sub.cm(1))
try:
    print(S().m())
except Exception as e:
    print(type(e).__name__, e)
""",
    """
import abc
from functools import singledispatchmethod
class Shape(abc.ABC):
    @singledispatchmethod
    @abc.abstractmethod
    def draw(self, x): ...
print(sorted(Shape.__abstractmethods__))
try:
    Shape()
except Exception as e:
    print(type(e).__name__, e)
class Circle(Shape):
    @singledispatchmethod
    def draw(self, x): return "circle base"
    @draw.register
    def _(self, x: int): return "circle int"
print(Circle().draw(1), Circle().draw("s"))
""",
    """
from functools import total_ordering
@total_ordering
class N:
    def __init__(self, v): self.v = v
    def __eq__(self, o): return isinstance(o, N) and self.v == o.v
    def __lt__(self, o): return self.v < o.v
    def __repr__(self): return "N(%r)" % self.v
print(sorted([N(3), N(1), N(2)]), N(1) <= N(1), N(2) >= N(2),
      N(1) > N(2), N.__le__.__name__)
class Base:
    def __lt__(self, o): return self.v < o.v
    def __eq__(self, o): return self.v == o.v
@total_ordering
class Sub(Base):
    def __init__(self, v): self.v = v
print(Sub(1) <= Sub(1), Sub(2) > Sub(1), Sub(1) >= Sub(2))
def make(root):
    ops = {"__lt__": lambda s, o: s.v < o.v,
           "__le__": lambda s, o: s.v <= o.v,
           "__gt__": lambda s, o: s.v > o.v,
           "__ge__": lambda s, o: s.v >= o.v}
    ns = {"__eq__": lambda s, o: s.v == o.v,
          "__init__": lambda s, v: setattr(s, "v", v),
          root: ops[root]}
    return total_ordering(type("K", (), ns))
for root in ("__lt__", "__le__", "__gt__", "__ge__"):
    K = make(root)
    print(root, K(1) < K(2), K(1) <= K(1), K(2) > K(1),
          K(2) >= K(2), K(1) == K(1), K(1) != K(2))
""",
    """
from functools import total_ordering
@total_ordering
class MyInt(int):
    def __eq__(self, o): return int(self) == o
print(MyInt(1) < MyInt(2), MyInt(1) <= MyInt(1),
      MyInt(2) > MyInt(1))
@total_ordering
class MyStr(str): pass
print(MyStr("a") < MyStr("b"), MyStr("a") <= MyStr("a"))
@total_ordering
class W:
    def __init__(self, v): self.v = v
    def __lt__(self, o):
        return NotImplemented if not isinstance(o, W) \\
            else self.v < o.v
    def __eq__(self, o):
        return NotImplemented if not isinstance(o, W) \\
            else self.v == o.v
print(W(1) <= W(1), W(1) >= W(2))
try:
    print(W(1) <= 5)
except Exception as e:
    print(type(e).__name__, e)
try:
    @total_ordering
    class Empty: pass
except Exception as e:
    print(type(e).__name__, e)
@total_ordering
class NoEq:
    def __init__(self, v): self.v = v
    def __lt__(self, o): return self.v < o.v
a = NoEq(1)
print(a <= a, NoEq(1) <= NoEq(1), NoEq(1) >= NoEq(1))
""",
    """
from __future__ import annotations
from functools import singledispatch
from decimal import Decimal
import datetime
class C: pass
@singledispatch
def f(x): return "base"
@f.register
def _(x: C): return "C"
@f.register
def _(x: "int | str"): return "union"
@f.register(Decimal)
def _(x): return "decimal"
@f.register(datetime.date)
def _(x): return "date"
print(f(C()), f(1), f("s"), f(Decimal(1)),
      f(datetime.date(2020, 1, 1)),
      f(datetime.datetime(2020, 1, 1)))
""",
    """
from functools import singledispatch
from typing import Protocol, runtime_checkable
@runtime_checkable
class Sized(Protocol):
    def __len__(self): ...
@singledispatch
def g(x): return "base"
@g.register(Sized)
def _(x): return "sized"
class Bag:
    def __len__(self): return 0
print(g(Bag()), g([1]), g(5))
class C: pass
@singledispatch
def h(x): return "base"
@h.register(type)
def _(x): return "type"
print(h(C), h(int), h(5))
class Meta(type): pass
class WithMeta(metaclass=Meta): pass
@singledispatch
def k(x): return "base"
@k.register(Meta)
def _(x): return "meta"
print(k(WithMeta), k(C))
@singledispatch
def e(x): return "base"
@e.register(ValueError)
def _(x): return "value error"
class MyErr(ValueError): pass
print(e(MyErr("x")), e(KeyError("y")))
""",
    """
import functools, pickle
from functools import partial, lru_cache, cached_property
print(pickle.loads(pickle.dumps(partial)) is partial,
      pickle.loads(
          pickle.dumps(functools.singledispatchmethod)).__name__,
      pickle.loads(
          pickle.dumps(functools.total_ordering)).__name__,
      functools.singledispatch.__module__,
      functools.singledispatchmethod.__qualname__)
@lru_cache(maxsize=None)
def fib(n): return n if n < 2 else fib(n - 1) + fib(n - 2)
print(fib(10), fib.cache_info())
class P:
    def __init__(self): self.n = 0
    @cached_property
    def val(self): self.n += 1; return 42
p = P()
print(p.val, p.val, p.n, partial(lambda a, b: a + b, 1)(2))
""",
    """
import typing
class Point(typing.NamedTuple):
    x: int
    y: int = 0
    kind = "pt"
    def total(self): return self.x + self.y
    @property
    def double(self): return self.x * 2
    @classmethod
    def origin(cls): return cls(0, 0)
    @staticmethod
    def label(): return "point"
p = Point(1)
print(p, Point(1, 2), Point(x=3, y=4), Point(y=5, x=6))
print(p.x, p.y, p.total(), p.double, Point.origin(), Point.label(),
      p.kind, Point.kind)
print(Point._fields, Point._field_defaults, Point.__annotations__,
      Point.__match_args__, Point.__bases__, Point.__doc__)
print(p._asdict(), p._replace(y=9), Point._make([3, 4]),
      Point._make(iter([5, 6])))
print(tuple(p), list(p), len(p), p[0], p[-1], p[1:], isinstance(p, tuple),
      isinstance(p, Point), issubclass(Point, tuple))
a, b = p
print(a, b, p == (1, 0), p == Point(1), hash(p) == hash((1, 0)),
      p < Point(1, 1), p + (9,), (9,) + p, p * 2)
for code in ["Point()", "Point(1, 2, 3)", "Point(1, z=2)",
             "Point(1, x=2)", "p.x = 9", "p.new = 1", "del p.x",
             "p._replace(z=1)", "Point._make([1])",
             "Point._make([1, 2, 3])"]:
    try:
        exec(code, {"Point": Point, "p": p})
    except Exception as e:
        print(code, type(e).__name__, e)
print(hasattr(p, "__dict__"), Point.__slots__)
""",
    """
import typing
P = typing.NamedTuple("P", [("a", int), ("b", str)])
Q = typing.NamedTuple("Q", a=int, b=str)
E = typing.NamedTuple("E")
print(P(1, "s"), Q(2, "t"), E(), P._fields, P.__annotations__,
      E._fields, bool(E()))
class Sub(P):
    def shout(self): return self.b.upper()
print(Sub(1, "hi"), Sub(1, "hi").shout())
for code in ["typing.NamedTuple()",
             "typing.NamedTuple('P', [('x', int)], y=str)",
             "typing.NamedTuple('P', [('_x', int)])",
             "typing.NamedTuple('P', [('class', int)])",
             "typing.NamedTuple('P', [('1x', int)])",
             "typing.NamedTuple('P', [('x', int), ('x', int)])",
             "typing.NamedTuple('class', [('x', int)])",
             "typing.NamedTuple(123, [])",
             "typing.NamedTuple('P', [(123, int)])",
             "typing.NamedTuple('P', x=typing.ClassVar[int])"]:
    try:
        eval(code, {"typing": typing})
    except Exception as e:
        print(code, type(e).__name__, e)
for code in ["class D(typing.NamedTuple):\\n    x: int = 1\\n    y: int",
             "class D(typing.NamedTuple):\\n    _x: int",
             "class D(typing.NamedTuple):\\n    x: typing.ClassVar[int] = 5",
             "class D(typing.NamedTuple):\\n    x: int\\n    __new__ = 1",
             "class D(typing.NamedTuple):\\n    x: int\\n    _make = 1",
             "class D(typing.NamedTuple, dict):\\n    x: int",
             "class D(typing.NamedTuple, total=False):\\n    x: int"]:
    try:
        exec(code, {"typing": typing})
    except Exception as e:
        print(type(e).__name__, e)
""",
    """
import typing, collections
class Point(typing.NamedTuple):
    x: int
    y: int = 0
class Sub(Point):
    def extra(self): return 99
print(Sub(1, 2), Sub(1).extra(), Sub._fields, Sub._make([3, 4]),
      Sub(1)._replace(y=7), type(Sub(1)._replace(y=7)))
class SubField(Point):
    z: int = 3
print(SubField(1, 2), SubField._fields, SubField.z,
      SubField.__annotations__)
try:
    print(SubField(1, 2, 3))
except Exception as e:
    print(type(e).__name__, e)
class SubNew(Point):
    def __new__(cls, x, y=0): return super().__new__(cls, x + 1, y)
print(SubNew(1), SubNew._make([1, 2]), SubNew(1)._replace(y=7))
class SubInit(Point):
    def __init__(self, x, y=0): self.tag = x * 10
print(SubInit(2), SubInit(2).tag, SubInit._make([2, 3]).__dict__)
class SubSlots(Point):
    __slots__ = ()
try:
    SubSlots(1).new = 1
except Exception as e:
    print(type(e).__name__, e)
s = Sub(1, 2)
s.new = 9
print(s.__dict__, s._asdict())
match s:
    case Sub(x, y): print("match", x, y)
C = collections.namedtuple("C", ["x", "y"], defaults=[9])
class C2(C):
    def m(self): return self.x * self.y
c = C2(2)
print(c, c.m(), C2._fields, c._asdict(), c._replace(y=5),
      C2._make([1, 2]), isinstance(c, C), isinstance(c, tuple))
class C3(C):
    z: int = 3
    def via_super(self):
        return super()._replace(y=3), super().x, super()._make([7, 8])
print(C3(1, 2), C3(1, 2).via_super())
for code in ["C2()", "C2(1, 2, 3)", "C2(z=1)", "c.x = 9"]:
    try:
        exec(code, {"C2": C2, "c": c})
    except Exception as e:
        print(code, type(e).__name__, e)
match c:
    case C2(x, y): print("cmatch", x, y)
""",
    """
import typing
from typing import Generic, TypeVar, NamedTuple
T = TypeVar("T")
class Box(NamedTuple, Generic[T]):
    val: T
print(Box(3), Box[int](4), type(Box[int](4)), Box.__parameters__,
      Box.__bases__)
class IntBox(Box[int]): pass
print(IntBox(5), IntBox._fields)
class G[T](NamedTuple):
    val: T
print(G(1), G.__parameters__, G[int](2), type(G[int](2)))
class Pair(NamedTuple, Generic[T]):
    first: T
    second: T = None
print(Pair("a"), Pair[int](1, 2))
""",
    """
import typing, collections, copy, pickle, json, dataclasses, operator
class Point(typing.NamedTuple):
    x: int
    y: int = 0
p = Point(1, 2)
print(copy.copy(p), copy.deepcopy(p),
      [pickle.loads(pickle.dumps(p, protocol=proto))
       for proto in range(6)])
print(json.dumps(p), json.dumps({"p": p}),
      operator.attrgetter("x")(p), operator.itemgetter(1)(p))
print(p.__getnewargs__(), p.__reduce_ex__(2)[1])
class Sub(Point): pass
s = Sub(3, 4)
s.new = 9
print(copy.copy(s).__dict__,
      pickle.loads(pickle.dumps(s)).__dict__)
C = collections.namedtuple("C", ["x", "y"], defaults=[9])
class C2(C): pass
print(copy.copy(C2(1)), copy.deepcopy(C2(1, 2)),
      pickle.loads(pickle.dumps(C2(1, 2))))
@dataclasses.dataclass
class Holder:
    point: Point
    n: int = 1
h = Holder(p)
print(h, dataclasses.asdict(h), copy.deepcopy(h),
      pickle.loads(pickle.dumps(h)))
print({p: "v"}[Point(1, 2)], len({p, Point(1, 2), (1, 2)}),
      sorted([Point(2), Point(1, 5), Point(1, 2)]))
""",
    """
import typing, inspect
class Point(typing.NamedTuple):
    x: int
    y: int = 0
p = Point(1, 2)
print(inspect.signature(Point), inspect.signature(Point.__new__),
      inspect.signature(Point._make), inspect.signature(p._make),
      inspect.signature(Point._replace),
      inspect.signature(p._replace))
print(inspect.getfullargspec(Point),
      inspect.isfunction(Point.__new__),
      inspect.ismethod(Point._make),
      inspect.isfunction(Point._replace))
print(typing.get_type_hints(Point), Point.__new__.__defaults__,
      Point.__new__.__annotations__)
print(Point.x, type(Point.x).__name__, Point.x.__doc__,
      Point.__new__.__doc__, Point._make.__doc__)
print([name for name, value in inspect.getmembers(p)
       if not name.startswith("__")])
print(sorted(name for name in dir(p)
             if not name.startswith("__")))
print(format(p), f"{p}", f"{p!r}")
try:
    print(format(p, ">20"))
except Exception as e:
    print(type(e).__name__, e)
""",
    """
from __future__ import annotations
import typing, inspect
class Point(typing.NamedTuple):
    x: int
    y: str = "a"
    def label(self) -> str: return self.y * self.x
print(Point(2), Point(2).label(), Point.__annotations__)
print(typing.get_type_hints(Point), inspect.signature(Point))
""",
    """
import typing
class Weird(typing.NamedTuple):
    self: int
    cls: int = 2
    count: int = 3
w = Weird(1)
print(w, Weird(self=4, cls=5, count=6), w.self, w.cls, w.count,
      w._replace(self=9))
class M(typing.NamedTuple):
    x: int
    def x(self): return 99
print(M(1), M(1).x, callable(M._field_defaults["x"]))
class Custom(typing.NamedTuple):
    x: int
    def __repr__(self): return "custom(%r)" % self.x
print(repr(Custom(1)), str(Custom(1)), [Custom(2)])
class EqOnly(typing.NamedTuple):
    x: int
    def __eq__(self, other): return True
print(EqOnly(1) == EqOnly(2), EqOnly.__hash__ is not None,
      hash(EqOnly(1)) == hash((1,)))
class Hook(typing.NamedTuple):
    x: int
    def __init_subclass__(**kw): print("hook", kw)
class HookChild(Hook, tag=1): pass
print(HookChild(1))
class Hook2(typing.NamedTuple):
    x: int
    @classmethod
    def __init_subclass__(cls, **kw):
        print("hook2", cls.__name__, kw)
class Hook2Child(Hook2, tag=2): pass
print(Hook2Child(1))
def make():
    class Local(typing.NamedTuple):
        a: int
        b: str = "z"
        def shout(self): return self.b.upper()
    return Local(1)
print(make(), make().shout(), make()._asdict())
""",
    """
import typing
from functools import singledispatch
class Point(typing.NamedTuple):
    x: int
    y: int = 0
@singledispatch
def describe(value): return "other"
@describe.register
def _(value: Point): return "point"
print(describe(Point(1)), describe((1, 2)), describe("s"))
match Point(1, 2):
    case Point(x, y): print("pos", x, y)
match Point(1, 2):
    case Point(x=x): print("kw", x)
match (1, 2):
    case Point(x, y): print("tuple", x, y)
    case _: print("no match")
class Cfg(typing.NamedTuple):
    point: Point
    tags: list[int] = []
    maybe: typing.Optional[str] = None
print(Cfg(Point(1)), typing.get_type_hints(Cfg))
print(Cfg(Point(1)).tags is Cfg(Point(2)).tags)
""",
    # contextlib/operator/itertools host-interop edges: the host
    # asynccontextmanager assigned our traceback stand-in to a
    # host exception (TypeError instead of the body's error),
    # operator.length_hint could not see __length_hint__, and a
    # custom exception raised in a callback a host iterator
    # (itertools.takewhile/groupby, enumerate, ...) invoked
    # leaked as the travelling wrapper in for/comprehensions.
    """
import contextlib, asyncio
class MyErr(Exception): pass
@contextlib.asynccontextmanager
async def acm(x):
    print("aenter", x)
    try:
        yield x + 1
    finally:
        print("aexit")
async def main():
    async with acm(1) as v:
        print("inside", v)
    for exc in [ValueError("v"), RuntimeError("r"),
                StopIteration("s"), StopAsyncIteration(),
                MyErr("m"), GeneratorExit(), KeyboardInterrupt()]:
        try:
            async with acm(2):
                raise exc
        except BaseException as e:
            print("caught", type(e).__name__, e is exc)
asyncio.run(main())
""",
    """
import contextlib, asyncio
class MyErr(Exception): pass
@contextlib.contextmanager
def cm(x):
    print("enter", x)
    try:
        yield x + 1
    finally:
        print("exit")
with cm(1) as v:
    print("inside", v)
for exc in [ValueError("v"), RuntimeError("r"),
            StopIteration("s"), MyErr("m"), GeneratorExit(),
            KeyboardInterrupt()]:
    try:
        with cm(2):
            raise exc
    except BaseException as e:
        print("caught", type(e).__name__, e is exc)
@contextlib.asynccontextmanager
async def sup():
    try:
        yield
    except MyErr:
        print("suppressed inside")
async def main():
    async with sup():
        raise MyErr("x")
    print("after sup")
asyncio.run(main())
""",
    """
import contextlib, asyncio
@contextlib.contextmanager
def two():
    yield 1
    yield 2
@contextlib.contextmanager
def none_():
    if False:
        yield
@contextlib.contextmanager
def again():
    try:
        yield 1
    except ValueError:
        yield 2
for make in (two, none_):
    try:
        with make() as v:
            print(v)
    except RuntimeError as e:
        print("err", e)
try:
    with again() as v:
        raise ValueError("x")
except RuntimeError as e:
    print("err", e)
c = two()
print(c.__enter__())
try:
    print(c.__exit__(None, None, None))
except RuntimeError as e:
    print("manual exit err", e)
print(two().__exit__(ValueError, ValueError("x"), None))
@contextlib.asynccontextmanager
async def atwo():
    yield 1
    yield 2
async def main():
    try:
        async with atwo() as v:
            print(v)
    except RuntimeError as e:
        print("aerr", e)
    a = atwo()
    print(await a.__aenter__())
    try:
        print(await a.__aexit__(None, None, None))
    except RuntimeError as e:
        print("manual aexit err", e)
    print(await atwo().__aexit__(ValueError, ValueError("x"), None))
asyncio.run(main())
""",
    """
import contextlib, asyncio
class MyErr(Exception): pass
@contextlib.contextmanager
def cm():
    '''sync doc'''
    print("enter")
    try:
        yield 5
    finally:
        print("exit")
c = cm()
print(c.__doc__, type(c).__name__, type(c).__module__,
      isinstance(c, contextlib.AbstractContextManager),
      isinstance(c, contextlib.ContextDecorator),
      type(c) is contextlib._GeneratorContextManager)
with c as v:
    print(v)
try:
    with c as v:
        print("again", v)
except AttributeError as e:
    print("reuse", type(e).__name__, e)
@cm()
def f(x):
    print("f", x)
    return x + 1
print(f(1), f(2))
@cm()
def boom():
    raise MyErr("custom")
try:
    boom()
except MyErr as e:
    print("decorator caught", e)
@cm()
def boom2():
    raise ValueError("host")
try:
    boom2()
except ValueError as e:
    print("decorator caught", e)
""",
    """
import contextlib, asyncio
class MyErr(Exception): pass
@contextlib.asynccontextmanager
async def acm():
    '''async doc'''
    print("aenter")
    try:
        yield 6
    finally:
        print("aexit")
a = acm()
print(a.__doc__, type(a).__name__,
      isinstance(a, contextlib.AbstractAsyncContextManager),
      isinstance(a, contextlib.AsyncContextDecorator),
      type(a) is contextlib._AsyncGeneratorContextManager)
@acm()
async def g(x):
    print("g", x)
    return x + 1
@acm()
async def boom():
    raise MyErr("custom")
@acm()
async def boom2():
    raise ValueError("host")
async def main():
    async with a as v:
        print(v)
    print(await g(1), await g(2))
    try:
        await boom()
    except MyErr as e:
        print("decorator caught", e)
    try:
        await boom2()
    except ValueError as e:
        print("decorator caught", e)
asyncio.run(main())
""",
    """
import operator
class Hint:
    def __length_hint__(self): return 7
print(operator.length_hint(Hint()), operator.length_hint(Hint(), 99))
class Bad:
    def __length_hint__(self): return "x"
try:
    print(operator.length_hint(Bad()))
except TypeError as e:
    print(type(e).__name__, e)
class Neg:
    def __length_hint__(self): return -5
try:
    print(operator.length_hint(Neg()))
except ValueError as e:
    print(type(e).__name__, e)
class NoHint:
    def __iter__(self): return iter([])
print(operator.length_hint(NoHint()), operator.length_hint(NoHint(), 5))
class Sized:
    def __len__(self): return 3
    def __length_hint__(self): return 9
print(operator.length_hint(Sized()))
class LenFails:
    def __len__(self): raise TypeError("no len")
    def __length_hint__(self): return 9
print(operator.length_hint(LenFails(), 5))
class MyList(list):
    def __length_hint__(self): return 99
print(operator.length_hint(MyList([1, 2])))
class MyInt(int): pass
class HintInt:
    def __length_hint__(self): return MyInt(6)
print(operator.length_hint(HintInt()))
print(operator.length_hint([1, 2], 5), operator.length_hint(object(), 5))
""",
    """
import operator
class MyErr(Exception): pass
class HintRaises:
    def __length_hint__(self): raise MyErr("hint fail")
try:
    print(operator.length_hint(HintRaises()))
except MyErr as e:
    print("caught", e)
for call in (lambda: operator.length_hint(),
             lambda: operator.length_hint([1], 2, 3),
             lambda: operator.length_hint([1], default=5),
             lambda: operator.length_hint(object(), "x")):
    try:
        print(call())
    except TypeError as e:
        print(type(e).__name__, e)
print(operator.length_hint(object(), True),
      operator.length_hint(object(), -5))
from operator import length_hint
print(length_hint([1, 2, 3]))
import contextlib
from contextlib import contextmanager, asynccontextmanager
print(contextmanager.__module__, asynccontextmanager.__module__,
      length_hint.__module__)
""",
    """
import itertools
class MyErr(Exception): pass
def key(x): raise MyErr("keyfail")
def gen():
    yield 1
    raise MyErr("genfail")
for name, make in [
        ("groupby", lambda: itertools.groupby([1, 2], key=key)),
        ("takewhile", lambda: itertools.takewhile(key, [1])),
        ("dropwhile", lambda: itertools.dropwhile(key, [1])),
        ("filterfalse", lambda: itertools.filterfalse(key, [1])),
        ("accumulate", lambda: itertools.accumulate(
            [1, 2], lambda a, b: key(a))),
        ("starmap", lambda: itertools.starmap(
            lambda a: key(a), [(1,)])),
        ("chain", lambda: itertools.chain(gen())),
        ("enumerate", lambda: enumerate(gen())),
        ("zip", lambda: zip(gen()))]:
    try:
        for x in make():
            print(name, x)
    except MyErr as e:
        print(name, "caught", e)
try:
    print([x for x in itertools.takewhile(key, [1])])
except MyErr as e:
    print("comp caught", e)
try:
    print([*itertools.takewhile(key, [1])])
except MyErr as e:
    print("star caught", e)
try:
    print(1 in itertools.takewhile(key, [1]))
except MyErr as e:
    print("in caught", e)
try:
    a, = itertools.takewhile(key, [1])
except MyErr as e:
    print("unpack caught", e)
""",
    """
import itertools
chain = itertools.chain([1, 2], [3])
print(iter(chain) is chain, type(chain).__name__, list(chain))
a, = [1]
print(a)
def f():
    a, = [2]
    b, = iter([3])
    return a, b
print(f())
for a, in [[4], [5]]:
    print(a)
print([a for a, in [[6], [7]]])
x = 8
y = x,
print(y)
del x,
try:
    print(x)
except NameError:
    print("x gone")
class It:
    def __iter__(self): return itertools.chain([1], [2])
print(list(It()), [v for v in It()])
def delegating():
    result = yield from itertools.chain([1, 2])
    yield result
print(list(delegating()))
""",
    """
import itertools
# enumerate/zip/map/filter are lazy: items (and function
# calls) happen only as the consumer pulls.
def gen():
    print("gen 1")
    yield 1
    print("gen 2")
    yield 2
e = enumerate(gen(), start=10)
print(type(e).__name__)
print(next(e))
print(list(e))
print(type(zip([1])).__name__, type(map(len, ["a"])).__name__,
      type(filter(None, [1])).__name__)
print(list(itertools.islice(map(lambda x: x * x,
                                itertools.count()), 4)))
print(list(zip([1, 2], "ab", strict=True)))
try:
    print(list(zip([1, 2], [3], strict=True)))
except ValueError as exc:
    print(type(exc).__name__, exc)
class MyErr(Exception): pass
def bad(x): raise MyErr("map fail")
try:
    for x in map(bad, [1]):
        print(x)
except MyErr as exc:
    print("map caught", exc)
try:
    for x in filter(bad, [1]):
        print(x)
except MyErr as exc:
    print("filter caught", exc)
print(list(filter(None, [0, 1, "", "x"])),
      list(map(len, ["a", "bb"])))
""",
    # collections/heapq/bisect/array host-interop edges:
    # subclassing Counter crashed outright (its plain Python
    # __init__ bound to the wrapper, whose super() check
    # fails), a defaultdict subclass's __missing__ override
    # was bypassed by the payload's factory, defaultdict
    # reprs leaked the builtin wrapper a factory is stored
    # as, host constructors iterated a payload instead of
    # an __iter__/keys override, subclass copy/+/*/| lost
    # the subclass type, and heapq/bisect stored a plain
    # int where an int subclass instance was pushed.
    """
from collections import Counter
class MC(Counter):
    def __missing__(self, key):
        return 99
c = MC("aab", c=1)
print(c, c.most_common(), c.total(), list(c.elements()))
print(c["a"], c["z"], "z" in c)
print(type(c.copy()).__name__, c.copy())
print(c + Counter(a=1), type(c + Counter()).__name__)
print(+c, type(+c).__name__, -MC(a=1))
c.update("a")
c.subtract(Counter(b=5))
print(c)
print(MC(), MC({"x": 3}), MC(x=3))
""",
    """
from collections import Counter
class MC(Counter):
    def update(self, iterable=None, **kwds):
        print("update", iterable, kwds)
        super().update(iterable, **kwds)
c = MC("aab", c=1)
print(c)
c.update("a", d=2)
print(c)
class Tagged(Counter):
    def __init__(self, *args, **kwds):
        super().__init__(*args, **kwds)
        self.tag = "t"
t = Tagged(a=2)
print(t, t.tag, type(t.copy()).__name__, t.copy().tag)
""",
    """
from collections import defaultdict
class DD(defaultdict):
    def __missing__(self, key):
        print("missing", key)
        return self.default_factory()
dd = DD(list, a=[1])
print(dd["a"], dd["z"], dd)
print(dd.get("q"), "q" in dd)
print(defaultdict(list), [defaultdict(int)],
      {"d": defaultdict(set)})
print(str(defaultdict(dict)), format(defaultdict(list)))
d = defaultdict(list)
d["self"] = d
print(repr(d))
class Fac:
    def __call__(self):
        return [42]
fac = Fac()
print(defaultdict(fac)["x"],
      defaultdict(fac).default_factory is fac)
try:
    defaultdict(5)
except TypeError as exc:
    print("TypeError", exc)
""",
    """
from collections import deque, OrderedDict, defaultdict
class D(deque): pass
class OD(OrderedDict): pass
class DD(defaultdict): pass
d = D([1, 2])
print(type(d.copy()).__name__, type(d + D([3])).__name__,
      type(d * 2).__name__, type(2 * d).__name__, d + D([3]))
print(type(deque([0]) + d).__name__)
od = OD(a=1)
print(type(od.copy()).__name__, type(od | {"b": 2}).__name__,
      type({"b": 2} | od).__name__, od | {"b": 2})
dd = DD(list, a=[1])
print(type(dd.copy()).__name__,
      type(dd | {"b": [2]}).__name__, dd.copy())
e = d
d += [3, 4]
print(d, e, d is e)
d *= 2
print(d, d is e)
plain = deque([1])
alias = plain
plain += [2]
print(plain, plain is alias)
""",
    """
from collections import Counter, deque, OrderedDict, ChainMap
class Weird(list):
    def __iter__(self):
        return iter([10, 20, 20])
w = Weird([1, 2])
print(list(w), Counter(w), deque(w), set(w))
class WM(dict):
    def keys(self):
        return ["x"]
    def __getitem__(self, key):
        return 99
m = WM(a=5)
print(dict(m), OrderedDict(m), Counter(m))
class Boom(Exception): pass
class BadMap(dict):
    def __getitem__(self, key):
        raise Boom("bad")
try:
    print(ChainMap(BadMap(), {"a": 1})["a"])
except Boom as exc:
    print("boom", exc)
print(ChainMap({"a": 1}, {"b": 2})["b"])
""",
    """
import heapq, bisect
class MyInt(int): pass
h = []
heapq.heappush(h, MyInt(3))
heapq.heappush(h, MyInt(1))
print(h, [type(x).__name__ for x in h])
print(heapq.heappop(h), type(heapq.heappop(h)).__name__)
h = [MyInt(5)]
print(type(heapq.heapreplace(h, MyInt(1))).__name__,
      type(h[0]).__name__)
a = [MyInt(1), MyInt(3)]
bisect.insort(a, MyInt(2))
print(a, [type(x).__name__ for x in a])
print(bisect.bisect_left(a, MyInt(3)),
      bisect.bisect(a, 2, key=lambda x: x * 10))
class Item:
    def __init__(self, p):
        self.p = p
    def __lt__(self, other):
        return self.p < other.p
    def __repr__(self):
        return "Item(%d)" % self.p
print(heapq.nsmallest(2, [Item(3), Item(1), Item(2)]))
print(list(heapq.merge([1, 3], [2, 4], key=lambda x: -x)))
""",
    """
from collections import OrderedDict, deque, Counter
class OD(OrderedDict): pass
od = OD(a=1)
print(OrderedDict.copy(od), type(OrderedDict.copy(od)).__name__)
print(OD.copy(od), type(OD.copy(od)).__name__)
class D(deque): pass
d = D([1])
deque.append(d, 2)
print(d, type(deque.copy(d)).__name__)
class L(list): pass
lst = L([1])
list.append(lst, 2)
print(lst, list.copy(lst), type(list.copy(lst)).__name__)
print(dict.get(od, "a"), list.__name__, list.__class__)
print(repr(OrderedDict.copy), repr(list.append))
class MC(Counter): pass
c = MC(a=2)
print(Counter.copy(c), type(Counter.copy(c)).__name__)
print(Counter.most_common(c), Counter.total(c))
""",
    """
from collections import deque, Counter
class D(deque):
    def __iter__(self):
        return iter([99])
print(repr(D([1, 2], maxlen=5)), str(D([1])), [D([1])])
print(list(D([1, 2]).copy()), D([1, 2]).copy())
class MC(Counter):
    def most_common(self, n=None):
        return [("x", 9)]
print(repr(MC(a=1)), [MC(a=1)], repr(MC()))
class Plain(deque): pass
p = Plain()
p.append(p)
print(repr(p))
""",
    """
from array import array
from collections import UserDict, UserList, UserString
class WL(list):
    def __iter__(self):
        return iter([7, 8])
print(array("i", WL([1, 2])), UserList(WL([1, 2])))
class WD(dict):
    def __getitem__(self, key):
        return 99
print(UserDict(WD(a=5)))
class WS(str):
    def __iter__(self):
        return iter("xy")
print(UserString(WS("ab")))
class A(array): pass
a = A("i", [1, 2])
a.append(3)
print(a, type(a + a).__name__, a.tolist())
class MyInt(int): pass
print(array("i", [MyInt(4)]), array("d", [1, 2.5]))
""",
    """
from collections import deque, OrderedDict, defaultdict
class D(deque):
    def __init__(self, *args, **kwds):
        super().__init__(*args, **kwds)
        self.tag = "d"
d = D([1], maxlen=3)
print(d, d.tag, d.copy(), d.copy().tag, d.copy().maxlen)
class OD(OrderedDict):
    def __init__(self, *args, **kwds):
        super().__init__(*args, **kwds)
        self.tag = "od"
od = OD(a=1)
print(od, od.copy(), od.copy().tag)
class DD(defaultdict):
    def __init__(self, *args, **kwds):
        super().__init__(*args, **kwds)
        self.tag = "dd"
dd = DD(list, a=[1])
print(dd, dd.copy(), dd.copy().tag, dd.copy()["z"])
""",
    # re/textwrap/plain-library-function host-interop edges:
    # the host re rejected a str/bytes subclass as pattern or
    # subject and a repl callable returning one, and plain
    # Python library functions (textwrap.dedent, os.path.join,
    # html.escape) type-checked their arguments against the
    # real str and refused the subclass wrapper.  re is now a
    # shim whose Pattern/Match keep the original pattern and
    # string objects, and plain host functions receive
    # payloads like host constructors do (an unbound host
    # method still keeps its self and its overrides).
    """
import re
class S(str): pass
print(re.findall(r"\\d+", S("a12b3")))
print(re.sub(r"\\d", "#", S("a1b2")), re.split(r",", S("a,b")))
m = re.match(r"(\\w+)", S("hi there"))
print(m.group(0), type(m.group(0)).__name__,
      type(m.string).__name__)
print(re.escape(S("a.b")), re.fullmatch(r"\\d+", S("42")).group(0))
class B(bytes): pass
print(re.findall(rb"\\d+", B(b"a12")))
mb = re.match(rb"(\\d+)", B(b"42x"))
print(mb.group(0), type(mb.group(0)).__name__,
      type(mb.string).__name__)
""",
    """
import re
class S(str): pass
p = re.compile(S(r"\\d+"))
print(type(p.pattern).__name__, p.findall(S("a12")),
      p.sub("#", S("a1")))
m = p.search(S("a42"))
print(m.group(0), type(m.string).__name__,
      type(m.re.pattern).__name__)
print(p.split(S("a1b2")),
      [x.group(0) for x in p.finditer(S("a1b2"))])
print(re.compile(r"\\d+") is re.compile(r"\\d+"),
      re.compile(p) is p)
print(re.compile(r"\\d+") is p,
      type(re.compile(r"\\d+").pattern).__name__)
try:
    re.compile(p, re.I)
except ValueError as exc:
    print("ValueError", exc)
print(type(p).__name__, isinstance(p, re.Pattern),
      type(m).__name__, isinstance(m, re.Match))
print(p.pattern, p.groups, p.groupindex, repr(p))
""",
    """
import re
class S(str): pass
def repl(m):
    return S("<" + m.group(0) + ":" +
             type(m.string).__name__ + ">")
print(re.sub(r"\\d+", repl, S("a12b")))
print(re.sub(r"\\d+", S("#"), "a1"))
p = re.compile(r"\\d+")
print(p.sub(lambda m: S("X"), "a1b"),
      p.subn(lambda m: "Y", "a1b22"))
class MyErr(Exception): pass
def bad(m):
    raise MyErr("boom")
try:
    re.sub(r"\\d", bad, "a1")
except MyErr as exc:
    print("caught", exc)
try:
    re.compile(S("("))
except re.error as exc:
    print("re.error", exc)
""",
    """
import re
class S(str): pass
m = re.match(r"(?P<word>\\w+) (\\d+)", "abc 42")
print(m.groupdict(), m.groups(), m.span(), m.start(2), m.end(2))
print(m.expand(S(r"\\2-\\g<word>")), m[1], bool(m))
try:
    print(m[0:2])
except IndexError as exc:
    print("IndexError", exc)
print(m.re.pattern, m.pos, m.endpos, m.lastindex, m.lastgroup)
p = re.compile(r"\\d+")
sc = p.scanner(S("a12b3"))
print(sc.search().group(0), sc.search().group(0),
      type(sc).__name__, sc.pattern is p)
print(re.purge())
import pickle, copy
q = pickle.loads(pickle.dumps(p))
print(q.findall("a12"), type(q).__name__,
      copy.copy(p) is p, copy.copy(m) is m)
try:
    pickle.dumps(m)
except TypeError as exc:
    print("TypeError", exc)
""",
    """
import textwrap
class S(str): pass
print(textwrap.dedent(S("    a\\n    b")))
print(textwrap.indent(S("a\\nb"), S("> ")))
print(textwrap.shorten(S("hello world foo"), width=12))
print(textwrap.wrap(S("hello world foo bar"), width=10))
print(textwrap.wrap("hello world", width=10,
                    initial_indent=S("> ")))
w = textwrap.TextWrapper(width=10)
print(w.wrap(S("hello world foo")))
""",
    """
import os.path, html, base64, urllib.parse
class S(str): pass
class B(bytes): pass
print(os.path.join(S("a"), S("b")))
print(os.path.basename(S("/x/y.txt")),
      os.path.splitext(S("f.txt")))
print(html.escape(S("<a>")), base64.b64encode(B(b"hi")))
print(urllib.parse.quote(S("a b")))
import string
print(string.capwords(S("hello world")))
""",
    """
import collections
class MyDict(collections.UserDict):
    def __getitem__(self, key):
        return "override:" + key
d = MyDict({"a": 1})
print(d.get("a"))
print(collections.UserDict.get(d, "a"))
print(collections.abc.Mapping.get(d, "a"))
class S(str): pass
print(collections.UserDict.get(d, S("a")))
""",
    """
import re
class I(int): pass
print(re.sub(r"a", "b", "aaa", count=I(2)))
print(re.split(r",", "a,b,c", maxsplit=I(1)))
p = re.compile(r"\\d+")
print(p.findall("a12b3", I(1)), p.search("a42", I(1)).group(0))
print(re.findall(r"a", "Aa", flags=re.IGNORECASE))
print(re.match("a", "a").group(I(0)))
""",
    """
import random
class MyStr(str): pass
class MyInt(int): pass
class MyFloat(float): pass
class MyBytes(bytes): pass
print((random.seed(MyStr("x")), random.random())[1])
print((random.seed(MyInt(42)), random.random())[1])
print((random.seed(MyFloat(1.5)), random.random())[1])
print((random.seed(MyBytes(b"x")), random.random())[1])
print((random.seed("abc", version=MyInt(1)), random.random())[1])
random.seed(42)
print(random.randint(MyInt(1), MyInt(6)), random.randrange(MyInt(10)))
print(random.uniform(MyFloat(0), MyFloat(1)))
random.seed(42)
print(random.getrandbits(MyInt(8)), random.randbytes(MyInt(4)))
print(random.Random(MyStr("x")).random())
try:
    random.seed([1])
except TypeError as exc:
    print("TypeError", exc)
""",
    """
import random
from collections.abc import Sequence
class MyList(list): pass
class MyStr(str): pass
class Seq:
    def __init__(self, xs): self.xs = list(xs)
    def __len__(self): return len(self.xs)
    def __getitem__(self, i): return self.xs[i]
    def __setitem__(self, i, v): self.xs[i] = v
Sequence.register(Seq)
random.seed(42)
print(random.sample(MyList([1, 2, 3, 4]), 2),
      random.sample(MyStr("abcd"), 2))
random.seed(42)
print(random.choice(MyList([10, 20, 30])),
      random.choices(MyList([1, 2, 3]), k=2))
random.seed(42)
xs = MyList([1, 2, 3, 4])
random.shuffle(xs)
print(xs, type(xs).__name__)
random.seed(7)
print(random.sample(Seq([1, 2, 3, 4]), 2))
random.seed(7)
seq = Seq([1, 2, 3, 4])
random.shuffle(seq)
print(seq.xs, random.choice(Seq([10, 20, 30])))
random.seed(42)
print(random.sample([1, 2], counts=MyList([2, 1]), k=2),
      random.choices([1, 2], weights=MyList([1, 1]), k=2))
try:
    random.sample({1, 2, 3}, 2)
except TypeError as exc:
    print("TypeError", exc)
""",
    """
import random
class MyRandom(random.Random):
    def random(self): return 0.5
    def getrandbits(self, k): return 1
r = MyRandom(1)
print(r.random(), r.uniform(0, 10), r.randint(1, 6),
      r.choice([10, 20, 30]), r.getrandbits(4),
      r.randrange(10))
xs = [1, 2, 3]
r.shuffle(xs)
print(xs, r.sample([1, 2, 3, 4], 2), r.choices([1, 2, 3], k=2))
print(r.gauss(0, 1), r.triangular(0, 10), r.expovariate(1))
print(r.betavariate(2, 2), r.gammavariate(2, 1),
      r.normalvariate(0, 1), r.lognormvariate(0, 1))
print(r.vonmisesvariate(0, 1), r.paretovariate(1),
      r.weibullvariate(1, 1), r.randbytes(2),
      r.binomialvariate(10, 0.5))
""",
    """
import random
class OnlyRandom(random.Random):
    def random(self): return 0.5
class OnlyBits(random.Random):
    def getrandbits(self, k): return 1
for cls in (OnlyRandom, OnlyBits):
    r = cls(1)
    print(cls.__name__, r._randbelow.__name__,
          r.randint(1, 6), r.randrange(10),
          r.choice([10, 20, 30]))
print(random.Random._randbelow.__qualname__,
      random.Random.__module__, random.Random.__bases__)
class SeedOverride(random.Random):
    def seed(self, a=None, version=2):
        self.seeded_with = a
        super().seed(123)
so = SeedOverride(999)
print(so.seeded_with, so.random(), so.__dict__)
""",
    """
import random, pickle, copy
class MR(random.Random):
    def random(self): return 0.5
    def tag(self): return "mr"
mr = MR(42)
print(mr.__dict__, vars(mr), mr.gauss_next)
mr.x = 6
print(mr.__dict__)
mr.gauss_next = 7.0
print(mr.gauss(0, 1), mr.__dict__)
print(copy.copy(MR(42)).tag(), copy.deepcopy(MR(42)).random())
print(pickle.loads(pickle.dumps(MR(42))).tag(),
      type(pickle.loads(pickle.dumps(MR(42)))).__name__)
r = random.Random(42)
state = r.getstate()
print(r.random())
r.setstate(state)
print(r.random(), r.__dict__)
print(pickle.loads(pickle.dumps(random.Random(42))).random())
print(type(random.seed).__name__, random.seed.__qualname__,
      type(random._inst).__name__)
""",
    """
import random
class MySR(random.SystemRandom):
    def random(self): return 0.25
print(MySR().uniform(0, 8), MySR().choices([1, 2], k=2))
sr = random.SystemRandom(1)
print(sr.seed(2), len(sr.randbytes(5)))
try:
    sr.getstate()
except NotImplementedError as exc:
    print("NotImplementedError", exc)
print(random.SystemRandom.__bases__[0].__name__)
""",
    """
import statistics
from decimal import Decimal
from fractions import Fraction
class MyInt(int): pass
class MyFloat(float): pass
class MyDec(Decimal): pass
class MyFrac(Fraction): pass
for cls, vals in ((MyInt, [1, 3]), (MyFloat, [1.0, 3.0]),
                  (MyDec, ["1", "3"]),
                  (MyFrac, [(1, 2), (1, 3)])):
    data = [cls(*v) if isinstance(v, tuple) else cls(v)
            for v in vals]
    print(cls.__name__, statistics.mean(data),
          type(statistics.mean(data)).__name__,
          statistics.pvariance(data), statistics.variance(data),
          statistics.pstdev(data), statistics.stdev(data))
print(statistics.mean([MyInt(1), 2.0]),
      type(statistics.mean([MyFloat(1.0), 2])).__name__)
print(statistics.mean(MyInt(x) for x in [1, 3]))
try:
    statistics.mean([Decimal(1), 2.0])
except TypeError as exc:
    print("TypeError", exc)
""",
    """
import statistics
from decimal import Decimal
class MyInt(int): pass
class MyDec(Decimal): pass
print(statistics.harmonic_mean([MyInt(2), MyInt(2)]),
      statistics.harmonic_mean([40, 60], weights=[5, 30]))
print(statistics.harmonic_mean([MyDec(1), MyDec(3)]),
      statistics.harmonic_mean([MyInt(5)]))
print(statistics.fmean([MyDec("1.5"), MyDec("2.5")]),
      statistics.fmean([1, 2], weights=[MyInt(1), MyInt(1)]))
print(statistics.geometric_mean([MyInt(2), MyInt(8)]),
      statistics.geometric_mean([MyDec(2), MyDec(8)]))
for fn in (lambda: statistics.mean([]),
           lambda: statistics.geometric_mean([0, 1]),
           lambda: statistics.fmean([1, 2], weights=[1])):
    try:
        fn()
    except statistics.StatisticsError as exc:
        print("StatisticsError", exc)
""",
    """
import statistics
from decimal import Decimal
class MyInt(int): pass
class MyDec(Decimal): pass
print(statistics.correlation([MyInt(1), MyInt(2)],
                             [MyInt(2), MyInt(4)]))
print(statistics.covariance([1, 2, 3], [1, 2, 3]),
      statistics.linear_regression([1, 2, 3], [2, 4, 6]))
print(statistics.correlation([1, 2, 3], [3, 2, 1],
                             method="ranked"))
print(statistics.linear_regression([1, 2, 3], [2, 4, 6],
                                   proportional=True))
try:
    statistics.correlation([MyDec(1), MyDec(2)],
                           [MyDec(2), MyDec(4)])
except TypeError as exc:
    print("TypeError", exc)
try:
    statistics.correlation([1, 1], [1, 2])
except statistics.StatisticsError as exc:
    print("StatisticsError", exc)
""",
    """
from collections import OrderedDict, Counter, UserDict
class MyOD(OrderedDict): pass
od = MyOD(a=1)
od.x = 2
print(od.__dict__, vars(od), od.x)
class MyCounter(Counter): pass
counter = MyCounter([1, 1])
counter.tag = "c"
print(counter.__dict__, counter.most_common())
class MyUD(UserDict): pass
ud = MyUD({"a": 1})
ud.y = 3
print(ud.__dict__, ud["a"])
print(od.most_common if hasattr(od, "most_common") else "no")
print(counter.most_common.__qualname__,
      counter.most_common.__module__)
""",
    """
import pathlib, os
class MyPure(pathlib.PurePosixPath): pass
class MyStr(str): pass
p = MyPure("a/b.txt")
print(p, type(p).__name__, p.name, p.suffix, p.stem, p.parts)
print(p.parent, type(p.parent).__name__, repr(p))
print(p.with_suffix(MyStr(".md")), type(p.with_suffix(".md")).__name__)
print(p.with_name("c"), p.with_stem("c"))
print(p / "c", type(p / "c").__name__, "x" / p, type("x" / p).__name__)
print(p.joinpath(MyStr("c")), type(p.joinpath("c")).__name__)
print(MyPure(MyStr("a"), MyStr("b")), MyPure(), MyPure(p))
print(list(p.parents), [type(x).__name__ for x in p.parents],
      repr(p.parents), len(p.parents), p.parents[0])
print(p.match(MyStr("*.txt")), p.is_relative_to(MyStr("a")))
print(p.relative_to(MyStr("a")), type(p.relative_to("a")).__name__)
print(os.fspath(p), isinstance(p, os.PathLike))
print(hash(p) == hash(pathlib.PurePosixPath("a/b.txt")))
""",
    """
import pathlib
class MyPath(pathlib.Path): pass
class MyPure(pathlib.PurePath): pass
class MyWin(pathlib.PureWindowsPath): pass
print(type(MyPath(".")).__name__, MyPath(".").exists(),
      MyPath(".").is_dir())
print(type(MyPath("a") / "b").__name__,
      type(MyPath("a").absolute()).__name__)
print(type(MyPath.cwd()).__name__, type(MyPath.home()).__name__)
print(MyPure("a/b"), type(MyPure("a/b")).__name__,
      type(MyPure("a/b").parent).__name__)
print(MyWin("a\\\\b"), type(MyWin("a\\\\b")).__name__)
class Tagged(pathlib.Path):
    def __init__(self, *args):
        super().__init__(*args)
        self.tag = "t"
tagged = Tagged(".")
print(tagged.tag, tagged.exists(), type(tagged / "x").__name__)
""",
    """
import datetime
class MyStr(str): pass
class MyInt(int): pass
class MyDate(datetime.date): pass
class MyDT(datetime.datetime): pass
class MyTime(datetime.time): pass
class MyTD(datetime.timedelta): pass
print(MyDate(2026, 1, 2) + datetime.timedelta(days=1),
      type(MyDate(2026, 1, 2) + datetime.timedelta(days=1)).__name__)
print(type(datetime.timedelta(days=1) + MyDate(2026, 1, 2)).__name__)
print(type(MyDate(2026, 1, 2) - datetime.timedelta(days=1)).__name__)
print(type(MyDate(2026, 1, 2) - MyDate(2026, 1, 1)).__name__)
print(type(MyDT(2026, 1, 2) + datetime.timedelta(days=1)).__name__)
print(type(MyTD(days=1) + MyTD(days=2)).__name__,
      type(MyTD(days=1) * 2).__name__)
print(MyDate(2026, 1, 2).replace(year=MyInt(2027)),
      type(MyDate(2026, 1, 2).replace(year=2027)).__name__)
print(type(MyDT(2026, 1, 2).replace(year=2027)).__name__,
      type(MyTime(1, 2).replace(hour=3)).__name__)
print(type(MyDT(2026, 1, 2).date()).__name__)
""",
    """
import datetime
class MyStr(str): pass
class MyInt(int): pass
class MyDate(datetime.date): pass
class MyDT(datetime.datetime): pass
print(datetime.date(2026, 1, 2).strftime(MyStr("%Y-%m-%d")))
print(MyDate(2026, 1, 2).strftime(MyStr("%Y")))
print(datetime.date.fromisoformat(MyStr("2026-01-02")))
print(type(MyDate.fromisoformat("2026-01-02")).__name__)
print(datetime.datetime.strptime(MyStr("2026-01-02"),
                                 MyStr("%Y-%m-%d")))
print(type(MyDT.strptime("2026-01-02", "%Y-%m-%d")).__name__)
print(datetime.time.fromisoformat(MyStr("01:02")))
print(MyDT.combine(MyDate(2026, 1, 2), datetime.time(1, 2)),
      type(MyDT.combine(datetime.date(2026, 1, 2),
                        datetime.time(1, 2))).__name__)
try:
    datetime.date(2026, 1, 2).strftime(MyInt(1))
except TypeError as exc:
    print("TypeError", exc)
""",
    """
import string
class MyStr(str): pass
class MyInt(int): pass
print(string.Formatter().format(MyStr("{0} and {1}"), 1, 2))
print(string.Formatter().vformat(MyStr("{0}"), (1,), {}))
print(list(string.Formatter().parse(MyStr("a{0}b"))))
print(string.Formatter().get_field(MyStr("0"), (1,), {}))
print("a,b,c".split(MyStr(",")))
try:
    "a,b".split(MyInt(1))
except TypeError as exc:
    print("TypeError", exc)
xs = []
xs.append(MyInt(3))
print([type(x).__name__ for x in xs])
""",
    """
class C:
    def __str__(self): return "STR"
    def __format__(self, spec): return "FMT:" + spec
class D:
    def __str__(self): return "STRD"
print(f"{C()}", f"{C()!s}", f"{C():}", f"{C():>5}", f"{D()}")
def show():
    c = C()
    return f"{c} {c!s}"
print(show())
print(format(C()), "{}".format(C()), "{:>5}".format(C()))
from decimal import Decimal
class MyDec(Decimal):
    def __str__(self): return "MYDEC"
print(f"{MyDec('1.5')}", format(MyDec("1.5")), str(MyDec("1.5")))
class MyInt(int):
    def __str__(self): return "MYINT"
print(f"{MyInt(5)}", f"{MyInt(5):03d}")
""",
    """
class C:
    @staticmethod
    def __new__(cls, x):
        obj = object.__new__(cls)
        obj.x = x
        return obj
print(C(5).x, type(C(5)).__name__, C.__new__(C, 6).x)
class D:
    @classmethod
    def __new__(cls, x):
        return object.__new__(cls)
try:
    D(5)
except TypeError as exc:
    print("TypeError", exc)
import pathlib
class P(pathlib.PurePosixPath):
    def __new__(cls, *args):
        return super().__new__(cls, *args)
print(P("a/b"), type(P("a/b")).__name__)
""",
    """
import operator, itertools
class MyStr(str): pass
class MyInt(int): pass
print(operator.add(1, MyInt(2)), operator.add("a", MyStr("b")))
print(operator.mul(3, MyStr("x")), sum([1, 2], MyInt(10)))
print(list(itertools.repeat(MyInt(7), 2)),
      [type(x).__name__ for x in itertools.repeat(MyInt(7), 2)])
print("".join([MyStr("a"), MyStr("b")]))
import datetime
class MyDate(datetime.date): pass
print(operator.add(datetime.timedelta(days=1), MyDate(2026, 1, 2)),
      type(operator.add(datetime.timedelta(days=1),
                        MyDate(2026, 1, 2))).__name__)
""",
    """
from decimal import Decimal, Context
import copy, pickle
class MyDec(Decimal): pass
class MyStr(str): pass
class MyCtx(Context): pass
try:
    MyDec("1.5").quantize(MyStr("0.01"))
except TypeError as exc:
    print("TypeError", exc)
mc = MyCtx(prec=3)
print(type(copy.copy(mc)).__name__,
      type(copy.deepcopy(mc)).__name__)
for proto in (0, 4):
    v = pickle.loads(pickle.dumps(mc, protocol=proto))
    print(proto, v.prec, type(v).__name__)
print(mc.create_decimal(MyStr("1.2345")),
      type(mc.create_decimal("1.5")).__name__)
""",
    """
from fractions import Fraction
import abc, copy, pickle
class Tagged(Fraction):
    def __new__(cls, *args, tag=None):
        obj = super().__new__(cls, *args)
        obj.tag = tag
        return obj
t = Tagged(1, 2, tag="x")
print(t, t.tag, type(t).__name__)
print(copy.copy(t).tag, copy.deepcopy(t).tag)
v = pickle.loads(pickle.dumps(t))
print(v, type(v).__name__, v.tag)
class MyFrac(Fraction):
    @classmethod
    def make(cls):
        return super().from_float(0.5)
print(MyFrac.make(), type(MyFrac.make()).__name__)
class Shape(abc.ABC):
    @classmethod
    def kind(cls):
        return "shape"
class Circle(Shape):
    @classmethod
    def kind(cls):
        return super().kind() + "/circle"
print(Circle.kind())
""",
    """
class A:
    def hi(self):
        return "A"
    @classmethod
    def kind(cls):
        return "A"
class B(A):
    @classmethod
    def kind(cls):
        return super().kind() + "/B"
    @staticmethod
    def make(obj):
        return super().hi()
    @property
    def x(self):
        return super().hi()
print(B.kind(), B.make(B()), B().x)
""",
    """
import uuid, copy, pickle
class MyUUID(uuid.UUID): pass
class MyStr(str): pass
class MyInt(int): pass
class MyBytes(bytes): pass
u = MyUUID("12345678-1234-5678-1234-567812345678")
print(u, repr(u), [u], type(u).__name__)
print(MyUUID(int=MyInt(5)), MyUUID(bytes=MyBytes(b"\\x00" * 16)))
print(MyUUID(bytes_le=MyBytes(b"\\x00" * 16)),
      MyUUID(hex=MyStr("12345678123456781234567812345678")))
class ViaSuper(uuid.UUID):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
print(ViaSuper(bytes=MyBytes(b"\\x00" * 16)))
ns = MyUUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")
print(uuid.uuid3(ns, "example.com"),
      uuid.uuid5(ns, MyStr("example.com")))
print(type(copy.copy(u)).__name__,
      type(copy.deepcopy(u)).__name__)
for proto in range(6):
    v = pickle.loads(pickle.dumps(u, protocol=proto))
    print(proto, v, type(v).__name__)
""",
    """
import ipaddress
class MyV4(ipaddress.IPv4Address): pass
class MyV6(ipaddress.IPv6Address): pass
class MyIface(ipaddress.IPv4Interface): pass
a = MyV4("192.168.1.1")
print(a, repr(a), [a], type(a + 1).__name__, type(a - 1).__name__)
print(MyV6("2001:db8::1"), repr(MyV6("2001:db8::1")),
      type(MyV6("2001:db8::1") + 1).__name__)
iface = MyIface("192.168.1.1/24")
print(iface, repr(iface), type(iface + 1).__name__,
      type(iface.ip).__name__, type(iface.network).__name__)
class StrV4(ipaddress.IPv4Address):
    def __str__(self):
        return "MYV4"
s = StrV4("10.0.0.1")
print(str(s), repr(s), f"{s}", format(s, ">10s"),
      s.exploded, s.compressed, format(s, "b"))
try:
    format(s, "d")
except TypeError as exc:
    print("TypeError", exc)
class StrV6(ipaddress.IPv6Address):
    def __str__(self):
        return "::1"
print(StrV6("2001:db8::1").exploded,
      StrV6("2001:db8::1").compressed)
""",
    """
import ipaddress, copy, pickle
class MyNet(ipaddress.IPv4Network): pass
class MyV4(ipaddress.IPv4Address): pass
net = MyNet("192.168.1.0/24")
print(net, repr(net), [net], type(net).__name__)
print([type(x).__name__ for x in net.subnets(new_prefix=25)],
      type(net.supernet()).__name__)
print([type(x).__name__ for x in
       net.address_exclude(MyNet("192.168.1.0/25"))])
print([type(x).__name__ for x in list(net.hosts())[:1]],
      type(net[0]).__name__,
      type(net.network_address).__name__)
print(MyV4("192.168.1.5") in net,
      MyNet("192.168.1.0/25") in net,
      net.overlaps(MyNet("192.168.1.128/25")))
print(sorted([MyNet("10.0.0.0/8"),
              ipaddress.IPv4Network("172.16.0.0/12")]))
host_route = MyNet("192.168.1.1/32")
print(list(host_route.subnets())[0] is host_route)
print(net.__reduce__()[0].__name__)
print(type(copy.copy(net)).__name__,
      type(copy.deepcopy(net)).__name__)
for proto in range(6):
    v = pickle.loads(pickle.dumps(net, protocol=proto))
    print(proto, v, type(v).__name__)
""",
    """
import ipaddress
class MyNet(ipaddress.IPv4Network): pass
class MyV4(ipaddress.IPv4Address): pass
print(list(ipaddress.collapse_addresses(
    [MyV4("192.168.1.0"), MyV4("192.168.1.1")])))
print(list(ipaddress.collapse_addresses(
    [MyNet("192.168.1.0/25"),
     ipaddress.IPv4Network("192.168.1.128/25")])))
a = MyV4("10.0.0.1")
print(ipaddress.get_mixed_type_key(a),
      ipaddress.get_mixed_type_key(a)[1] is a)
print(ipaddress.get_mixed_type_key(MyNet("10.0.0.0/8")))
print(sorted([MyNet("10.0.0.0/8"), a],
             key=ipaddress.get_mixed_type_key))
print(list(ipaddress.summarize_address_range(
    MyV4("192.168.1.0"), MyV4("192.168.1.255"))))
""",
    """
import statistics, pickle
from decimal import Decimal
from fractions import Fraction
class MyInt(int): pass
class MyDec(Decimal): pass
class MyFrac(Fraction): pass
class MyND(statistics.NormalDist): pass
print(statistics.median([MyInt(1), MyInt(3), MyInt(2)]),
      statistics.median([MyDec(1), MyDec(2)]),
      type(statistics.median([MyDec(1), MyDec(2)])).__name__)
print(statistics.median([MyFrac(1, 2), MyFrac(1, 3)]),
      statistics.mode([MyInt(1), MyInt(1), MyInt(2)]))
print(statistics.quantiles([MyInt(1), MyInt(2), MyInt(3),
                            MyInt(4)]))
nd = MyND(0, 1)
print(nd, type(nd).__name__, nd.pdf(0))
for proto in (0, 4):
    v = pickle.loads(pickle.dumps(nd, protocol=proto))
    print(proto, v, type(v).__name__)
class Custom:
    pass
try:
    statistics.NormalDist(0, 1).pdf(MyDec(0))
except TypeError as exc:
    print("TypeError", exc)
try:
    statistics.NormalDist(0, 1).pdf(Custom())
except TypeError as exc:
    print("TypeError", exc)
""",
    """
import enum, json, pickle, copy
class Status(str, enum.Enum):
    OK = "ok"
    NO = "no"
print(Status.OK, repr(Status.OK), Status.OK.value,
      isinstance(Status.OK, str), Status.OK.upper(),
      Status.OK + "!", list(Status), Status("ok"),
      Status["NO"], type(Status.OK).__name__)
print(json.dumps(Status.OK), format(Status.OK),
      f"{Status.OK:>10}", pickle.loads(pickle.dumps(Status.OK))
      is Status.OK, copy.copy(Status.OK) is Status.OK)
class M(int, enum.Enum):
    A = 5
class Point(tuple, enum.Enum):
    A = (1, 2)
class B(bytes, enum.Enum):
    A = b"x"
class F(float, enum.Enum):
    A = 1.5
print(M.A, M.A + 1, isinstance(M.A, int), Point.A,
      Point.A.value, tuple(Point.A), B.A, B.A + b"y",
      F.A, F.A + 1)
""",
    """
import enum
class Mixin:
    def label(self):
        return "L" + str(self.value)
    @property
    def doubled(self):
        return self.value * 2
    @classmethod
    def names(cls):
        return [member.name for member in cls]
    @staticmethod
    def hello():
        return "hello"
class C(Mixin, enum.Enum):
    A = 3
    def extra(self):
        return "ex" + self.name
print(C.A, C.A.label(), C.A.doubled, C.names(),
      C.A.hello(), C.A.extra(), isinstance(C.A, Mixin),
      isinstance(C.A, C), issubclass(C, Mixin),
      C.__bases__[0] is Mixin)
class MyStr(str):
    def shout(self):
        return self.upper() + "!"
class S(MyStr, enum.Enum):
    A = "a"
print(S.A, S.A.shout(), type(S.A.value).__name__,
      S._member_type_ is MyStr)
class Base:
    def who(self):
        return "base"
class Mid(Base):
    def who(self):
        return "mid>" + super().who()
class D(Mid, enum.Enum):
    A = 1
print(D.A.who(), isinstance(D.A, Base))
""",
    """
import enum, dataclasses
class P(tuple, enum.Enum):
    def __new__(cls, pair):
        obj = tuple.__new__(cls, pair)
        obj.x = pair[0]
        obj.y = pair[1]
        return obj
    A = (1, 2)
print(P.A, P.A.x, P.A.y, tuple(P.A), P.A.value)
class NewMixin:
    def __new__(cls, a, b):
        obj = object.__new__(cls)
        obj.a = a
        obj.b = b
        return obj
class E(NewMixin, enum.Enum):
    A = (1, 2)
print(E.A, E.A.a, E.A.b, type(E.A.value).__name__)
class InitMixin:
    def __init__(self, a, b):
        self.a = a
        self.b = b
class F(InitMixin, enum.Enum):
    A = (1, 2)
print(F.A.a, F.A.b, F.A.value)
@dataclasses.dataclass
class PointMixin:
    x: int
    y: int
class Q(PointMixin, enum.Enum):
    A = (1, 2)
print(Q.A, Q.A.x, Q.A.y, Q.A.value,
      Q.A.value == PointMixin(1, 2))
""",
    """
import enum
class Mixin:
    def label(self):
        return "L" + str(self.value)
class MF(Mixin, enum.Flag):
    A = enum.auto()
    B = enum.auto()
print(MF.A, MF.A.value, MF.A | MF.B, (MF.A | MF.B).value,
      list(MF.A | MF.B))
class SF(str, enum.Flag):
    A = "a"
print(SF.A, SF.A.value)
@enum.unique
class U(str, enum.Enum):
    A = "a"
    B = "b"
print(list(U))
class WithMissing(str, enum.Enum):
    A = "a"
    @classmethod
    def _missing_(cls, value):
        return cls.A
print(WithMissing("zzz"))
try:
    class Sub(U):
        pass
except TypeError as exc:
    print("TypeError", exc)
F = enum.Enum("F", {"X": "x"}, type=str)
print(F.X, F.X.upper())
G = enum.Enum("G", {"A": 1}, type=Mixin)
print(G.A, G.A.label())
""",
    """
from abc import ABC, abstractmethod
class Mixin:
    def label(self):
        return "L"
class C(Mixin, ABC):
    @abstractmethod
    def go(self):
        pass
class D(C):
    def go(self):
        return "go"
print(D().label(), D().go(), isinstance(D(), Mixin),
      isinstance(D(), ABC), issubclass(D, Mixin))
try:
    C()
except TypeError as exc:
    print("TypeError", exc)
""",
    """
import weakref
class E:
    __slots__ = ("x",)
class E2:
    __slots__ = ()
class G(int):
    pass
for obj in (E(), E2(), G(3)):
    try:
        weakref.ref(obj)
    except TypeError as exc:
        print("TypeError", exc)
class D(list):
    pass
class H(str):
    pass
d = D([1])
h = H("a")
print(weakref.ref(d)() is d, weakref.ref(h)() is h,
      "__weakref__" in dir(d), "__weakref__" in dir(E()))
class C:
    pass
c = C()
r = weakref.ref(c)
print(r() is c, "PyInstance" in repr(r), "'C'" in repr(r),
      weakref.getweakrefcount(c), c.__weakref__ is r,
      type(r).__name__, isinstance(r, weakref.ref))
class S:
    __slots__ = ("__weakref__",)
s = S()
print(weakref.ref(s)() is s)
""",
    """
import weakref, gc, collections, datetime
class MyOD(collections.OrderedDict):
    pass
class MySet(set):
    pass
class MyCounter(collections.Counter):
    pass
class MyDate(datetime.date):
    pass
for obj in (MyOD(), MySet([1]), MyCounter(), MyDate(2020, 1, 1)):
    r = weakref.ref(obj)
    print(type(obj).__name__, r() is obj,
          "__weakref__" in dir(obj))
class E:
    __slots__ = ("x",)
class D(list):
    def total(self):
        return sum(self)
for label, make in [
        ("wvd", lambda: weakref.WeakValueDictionary(a=E())),
        ("wkd", lambda: weakref.WeakKeyDictionary({E(): 1})),
        ("ws", lambda: weakref.WeakSet([E()])),
        ("finalize", lambda: weakref.finalize(E(), print)),
        ("proxy", lambda: weakref.proxy(E()))]:
    try:
        make()
    except TypeError as exc:
        print(label, "TypeError", exc)
d = D([1, 2])
wvd = weakref.WeakValueDictionary()
wvd["d"] = d
print(wvd["d"] is d, weakref.proxy(d).total())
seen = []
class F:
    pass
obj = F()
r = weakref.ref(obj, lambda ref: seen.append(ref() is None))
del obj
gc.collect()
print(seen, r(), "dead" in repr(r))
""",
    """
import string, re
class MyTemplate(string.Template):
    delimiter = "%"
print(MyTemplate("hi %name").substitute(name="x"))
class T2(string.Template):
    idpattern = "[a-z]+"
print(T2("hi $name123").safe_substitute(name="x"))
class T3(string.Template):
    braceidpattern = "[a-z]+"
print(T3("hi ${name}123").safe_substitute(name="x"))
class T4(string.Template):
    flags = re.IGNORECASE
print(T4("hi $NAME").substitute(NAME="x"))
class T5(MyTemplate):
    pass
class T6(MyTemplate):
    delimiter = "@"
print(T5("hi %name").substitute(name="y"),
      T6("hi @name").substitute(name="z"),
      string.Template("hi $name").substitute(name="w"))
class WithPattern(string.Template):
    pattern = r"\\$(?P<named>[a-z]+)"
print(WithPattern("hi $name").substitute(name="v"))
T7 = type("T7", (string.Template,), {"delimiter": "%"})
print(T7("hi %name").substitute(name="u"))
""",
    """
import string
class MyTemplate(string.Template):
    delimiter = "%"
    def __init_subclass__(cls, **kw):
        super().__init_subclass__(**kw)
        cls.tag = "tagged"
class Sub(MyTemplate):
    pass
class SubAt(MyTemplate):
    delimiter = "@"
print(Sub("hi %name").substitute(name="x"), Sub.tag,
      SubAt("hi @name").substitute(name="y"), SubAt.tag)
""",
    # the missing builtins: compile/eval/exec code objects,
    # catchable SyntaxError, sandbox __builtins__, warnings,
    # site builtins, breakpoint, __build_class__
    """
code = compile('x + 1', 'f.py', 'eval')
print(eval(code, {'x': 41}))
print(code.co_name, code.co_filename, code.co_firstlineno,
      code.co_flags)
ns = {}
print(exec(compile('y = 3', 'f.py', 'exec'), ns), ns['y'])
print(eval(compile('1 + 2', 'f.py', 'single')))
for args in [('x=1\\ny=2', 'f', 'single'), ('', 'f', 'eval'),
             ('return 1', 'f', 'exec'), ('break', 'f', 'exec'),
             ('await x', 'f', 'eval'), ('1', 'f', 'bogus')]:
    try:
        compile(*args)
        print('compiled', args[2])
    except Exception as e:
        print(type(e).__name__, getattr(e, 'msg', e))
""",
    """
ns = {}
exec(compile('assert False\\nx = __debug__', 'f', 'exec',
             optimize=1), ns)
print(ns['x'], __debug__)
ns = {}
exec(compile('\"\"\"doc\"\"\"\\ndef f():\\n    \"\"\"fdoc\"\"\"\\n'
             '    return 1', 'f', 'exec', optimize=2), ns)
print(ns['f'].__doc__)
try:
    exec(compile('assert False', 'f', 'exec', optimize=0), {})
except AssertionError:
    print('assert kept')
print(eval(compile(b'40 + 2', 'f', 'eval')))
ns = {}
exec(compile(b'# coding: latin-1\\nx = "\\xe9"', 'f', 'exec'), ns)
print(ns['x'])
""",
    """
print(eval('1 + 2', {'__builtins__': {}}))
try:
    eval('len([1])', {'__builtins__': {}})
except NameError as e:
    print('NameError', e)
print(eval('len([1])', {'__builtins__': {'len': lambda x: 99}}))
ns = {}
exec('import math\\nz = math.floor(2.5)', ns)
print(ns['z'], type(ns['__builtins__']).__name__)
loc = {}
exec('y = 7', {}, loc)
print(loc)
g = {'x': 1}
exec('x = 2\\ny = 3', g, loc)
print(g.get('x'), loc)
try:
    eval('1', [])
except TypeError as e:
    print('TypeError', e)
try:
    eval(123)
except TypeError as e:
    print('TypeError', e)
""",
    """
def g():
    return 42
print(eval(g.__code__), exec(g.__code__))
x = 10
def h():
    return x
print(eval(h.__code__, {'x': 99}))
def f(a):
    return a
try:
    eval(f.__code__)
except TypeError as e:
    print('TypeError', 'missing' in str(e))
code = compile('40 + 2', 'a.py', 'eval').replace(
    co_filename='b.py')
print(code.co_filename, eval(code))
for src in ('x +', 'def broken(:'):
    try:
        eval(src)
    except SyntaxError as e:
        print('SyntaxError', e.filename, e.lineno)
try:
    exec('__debug__ = False')
except SyntaxError as e:
    print('SyntaxError', e.msg)
""",
    """
import builtins
print(builtins.len is len, builtins.eval is eval,
      builtins.compile is compile)
print(builtins.__name__, builtins.__package__)
print('UserWarning' in dir(builtins),
      'compile' in dir(builtins),
      'breakpoint' in dir(builtins))
from builtins import len as blen
print(blen is len)
print(__builtins__ is builtins
      or __builtins__ is builtins.__dict__)
print(eval('__name__', {}))
print(__name__, __package__, __spec__)
""",
    """
for name in ('BlockingIOError', 'BrokenPipeError',
             'BufferError', 'ChildProcessError',
             'ConnectionAbortedError', 'FileExistsError',
             'FloatingPointError', 'IOError',
             'IsADirectoryError', 'NotADirectoryError',
             'ProcessLookupError', 'ReferenceError',
             'SystemError', 'TabError', 'UnicodeDecodeError',
             'UnicodeEncodeError', 'UnicodeError', 'Warning',
             'UserWarning', 'DeprecationWarning',
             'FutureWarning', 'RuntimeWarning',
             'SyntaxWarning', 'EnvironmentError'):
    print(name, issubclass(eval(name), BaseException))
print(IOError is OSError, EnvironmentError is OSError)
try:
    b'\\xff'.decode('utf-8')
except UnicodeDecodeError as e:
    print('ude', e.encoding)
import warnings
class MyWarn(UserWarning):
    pass
with warnings.catch_warnings(record=True) as w:
    warnings.simplefilter('always')
    warnings.warn('careful', MyWarn)
    print(len(w), w[0].category.__name__,
          str(w[0].message))
print(issubclass(MyWarn, Warning))
""",
    """
print(repr(exit), repr(quit))
print(type(copyright).__name__, type(license).__name__,
      type(help).__name__)
try:
    exit(3)
except SystemExit as e:
    print('exit', e.code)
import sys, os
sys.breakpointhook = lambda *a, **k: print('hook', a, k)
breakpoint(1, x=2)
sys.breakpointhook = sys.__breakpointhook__
os.environ['PYTHONBREAKPOINT'] = '0'
breakpoint()
print('after')
del os.environ['PYTHONBREAKPOINT']
""",
    """
def body():
    x = 1
C = __build_class__(body, 'C')
print(C.__qualname__, C.__module__, hasattr(C, 'x'))
class Base:
    pass
D = __build_class__(body, 'D', Base)
print(issubclass(D, Base))
class Meta(type):
    @classmethod
    def __prepare__(mcls, name, bases, **kw):
        return {'x': 1}
E = __build_class__(lambda: None, 'E', metaclass=Meta)
print(E.x, E.__qualname__)
for bad in (lambda: __build_class__(42, 'X'),
            lambda: __build_class__(body, 42)):
    try:
        bad()
    except TypeError as e:
        print('TypeError', e)
""",
    """
import ast, asyncio
async def coro():
    return 42
ns = {'coro': coro}
result = eval(compile('x = await coro()\\nx + 1', 'f', 'exec',
                      ast.PyCF_ALLOW_TOP_LEVEL_AWAIT), ns)
print(asyncio.run(result), ns.get('x'))
print(asyncio.run(eval(
    compile('await coro()', 'f', 'eval',
            ast.PyCF_ALLOW_TOP_LEVEL_AWAIT), {'coro': coro})))
print(compile('await coro()', 'f', 'eval',
              ast.PyCF_ALLOW_TOP_LEVEL_AWAIT).co_flags)
import sys
seen = []
sys.displayhook = lambda v: seen.append(v)
eval(compile('40 + 2', 'f', 'single'))
eval(compile('None', 'f', 'single'))
print(seen)
sys.displayhook = sys.__displayhook__
""",
    """
import __future__
code = compile('def h(x: Undefined): pass', 'f', 'exec',
               __future__.annotations.compiler_flag)
ns = {}
exec(code, ns)
print(ns['h'].__annotations__)
try:
    exec(compile('def g(x: Undefined): pass', 'f', 'exec'), {})
except NameError:
    print('NameError')
from pathlib import Path
print(compile('1', Path('p.py'), 'eval').co_filename)
print(compile('1', b'b.py', 'eval').co_filename)
print(eval(compile(source='6 * 7', filename='f', mode='eval')))
x = 10
def f(a):
    b = a + 1
    return eval('x + b'), sorted(eval('locals()'))
print(f(1))
""",
    # html.parser / email subclassing: a plain host base
    # whose methods call zero-argument super() carries a
    # real payload, and overrides dispatch like CPython
    """
from html.parser import HTMLParser
class P(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.events = []
    def handle_starttag(self, tag, attrs):
        self.events.append(('start', tag, attrs,
                            self.get_starttag_text(),
                            self.getpos()))
    def handle_endtag(self, tag):
        self.events.append(('end', tag))
    def handle_data(self, data):
        self.events.append(('data', data))
    def handle_comment(self, data):
        self.events.append(('comment', data))
    def handle_decl(self, decl):
        self.events.append(('decl', decl))
    def handle_entityref(self, name):
        self.events.append(('entity', name))
    def handle_charref(self, name):
        self.events.append(('charref', name))
p = P()
p.feed("<!DOCTYPE html><p class='x'>hi &amp; &#65;</p><!--c-->")
p.close()
for event in p.events:
    print(event)
print(type(p).__name__, isinstance(p, HTMLParser),
      p.convert_charrefs)
print(sorted(k for k in vars(p) if not k.startswith('_')))
""",
    """
from html.parser import HTMLParser
class P(HTMLParser):
    CDATA_CONTENT_ELEMENTS = ('script', 'style', 'xmp')
    @property
    def marker(self):
        return 'prop'
    def reset(self):
        print('reset override')
        return super().reset()
    def handle_data(self, data):
        print('data', repr(data), self.marker,
              self.CDATA_CONTENT_ELEMENTS)
class Sub(P):
    pass
s = Sub()
s.feed('<xmp>a<b</xmp>')
s.close()
print(type(s).__name__, isinstance(s, P),
      'feed' in dir(s), 'handle_data' in dir(s))
import weakref
print(weakref.ref(s)() is s, hash(s) == hash(s), bool(s))
class R(HTMLParser):
    def __repr__(self):
        return 'R-repr'
    def __getattr__(self, name):
        return 'ga:' + name
r = R()
print(repr(r), str(r), r.missing_attr)
""",
    """
from email.message import EmailMessage
class MyStr(str):
    pass
class M(EmailMessage):
    def describe(self):
        return 'M:' + str(self['Subject'])
m = M()
m['Subject'] = MyStr('hi')
m['From'] = 'a@b.c'
m.set_content(MyStr('body'))
print(m.describe(), m.get_content().strip(),
      type(m).__name__, isinstance(m, EmailMessage))
m.add_alternative(MyStr('<b>hi</b>'), subtype='html')
print([type(part).__name__ for part in m.iter_parts()])
print([part.describe() for part in m.iter_parts()])
print([part.get_content_type() for part in m.iter_parts()],
      m.is_multipart())
""",
    """
from email.message import EmailMessage
class MyStr(str):
    pass
class MyBytes(bytes):
    pass
m = EmailMessage()
m['Subject'] = MyStr('hi')
m['From'] = 'a@b.c'
m['To'] = 'd@e.f'
m.set_content(MyStr('body'), subtype=MyStr('plain'))
print(m.get_content().strip())
m.add_attachment(MyBytes(b'data'),
                 maintype=MyStr('application'),
                 subtype=MyStr('octet-stream'),
                 filename=MyStr('x.bin'))
parts = list(m.iter_attachments())
print(len(parts), parts[0].get_filename(),
      parts[0].get_content())
print(m.as_string().splitlines()[0])
fresh = EmailMessage()
try:
    fresh.set_content(MyBytes(b'x'))
except TypeError as e:
    print('TypeError', e)
""",
    # os.environ / xml.etree subclass values: a C mapping
    # or C descriptor rejects the wrapper, so the payload
    # retries / arrives, while a plain dict keeps identity
    """
import os
class MyStr(str):
    pass
os.environ[MyStr('PYRO_TEST_X')] = MyStr('hello')
print(os.environ[MyStr('PYRO_TEST_X')],
      os.environ.get(MyStr('PYRO_TEST_X')),
      os.getenv(MyStr('PYRO_TEST_X')),
      MyStr('PYRO_TEST_X') in os.environ)
os.environ.update({MyStr('PYRO_TEST_Y'): MyStr('2')})
print(os.environ.setdefault(MyStr('PYRO_TEST_Y'),
                            MyStr('3')),
      os.environ.pop(MyStr('PYRO_TEST_Y')))
del os.environ[MyStr('PYRO_TEST_X')]
print(os.environ.get('PYRO_TEST_X'))
try:
    os.environ[MyStr('PYRO_TEST_MISSING')]
except KeyError as e:
    print('KeyError', e, type(e.args[0]).__name__)
try:
    del os.environ[MyStr('PYRO_TEST_MISSING')]
except KeyError as e:
    print('KeyError', e, type(e.args[0]).__name__)
try:
    os.environ[MyStr('PYRO_TEST_X')] = 123
except TypeError as e:
    print('TypeError', e)
""",
    """
import os
class MyBytes(bytes):
    pass
class MyStr(str):
    pass
class MyInt(int):
    pass
os.environb[MyBytes(b'PYRO_TEST_B')] = MyBytes(b'1')
print(os.environb[MyBytes(b'PYRO_TEST_B')],
      os.environb.get(MyBytes(b'PYRO_TEST_B')))
del os.environb[MyBytes(b'PYRO_TEST_B')]
print(os.environb.get(b'PYRO_TEST_B'))
d = {}
key = MyStr('k')
d[key] = MyInt(7)
print(list(d)[0] is key, type(d[key]).__name__, d[key])
try:
    d.pop(MyStr('missing'))
except KeyError as e:
    print('KeyError', e, type(e.args[0]).__name__)
import types
ns = types.SimpleNamespace()
ns.x = MyStr('kept')
print(type(ns.x).__name__, ns.x)
""",
    """
import xml.etree.ElementTree as ET
import io
class MyStr(str):
    pass
root = ET.fromstring(MyStr('<a x="1"><b>hi</b></a>'))
print(root.tag, root.attrib,
      root.find(MyStr('b')).text,
      [child.tag for child in root.iter(MyStr('b'))])
el = ET.Element(MyStr('c'))
el.tag = MyStr('d')
el.text = MyStr('t')
el.tail = MyStr('tail')
el.set(MyStr('k'), MyStr('v'))
root.append(el)
print(ET.tostring(root))
print(el.get(MyStr('k')), el.get(MyStr('nope'),
                                  MyStr('default')))
el.text = None
buffer = io.BytesIO()
ET.ElementTree(root).write(buffer)
print(buffer.getvalue())
""",
    """
from html.parser import HTMLParser
from email.message import EmailMessage
import copy, pickle
class P(HTMLParser):
    def handle_data(self, data):
        print('data', data)
p = P()
p.feed('<p>x</p>')
p2 = copy.copy(p)
print('copy', type(p2).__name__)
p2.feed('<p>y</p>')
p2.close()
for proto in range(6):
    p3 = pickle.loads(pickle.dumps(p, protocol=proto))
    print('pickle', proto, type(p3).__name__)
    p3.feed('<p>z</p>')
    p3.close()
class M(EmailMessage):
    pass
m = M()
m['Subject'] = 'hi'
m.set_content('body')
m.add_alternative('<b>hi</b>', subtype='html')
m2 = copy.deepcopy(m)
print('deepcopy', type(m2).__name__,
      [type(part).__name__ for part in m2.iter_parts()])
for proto in range(6):
    m3 = pickle.loads(pickle.dumps(m, protocol=proto))
    print('pickle', proto, type(m3).__name__, m3['Subject'],
          [type(part).__name__
           for part in m3.iter_parts()])
""",
    """
import configparser
from string import Template
class C(configparser.ConfigParser):
    pass
c = C()
c.read_string('[s]\\na = 1\\n')
c.set('s', 'b', '2')
print(c['s']['a'], c['s']['b'], list(c.items('s')))
c.add_section('t')
print(c.sections())
class T(Template):
    delimiter = '@'
print(T('hi @name').substitute(name='x'))
import logging
class H(logging.Handler):
    def emit(self, record):
        print('emit', record.getMessage())
handler = H()
logger = logging.getLogger('pyro-test')
logger.handlers = [handler]
logger.setLevel(logging.INFO)
logger.propagate = False
logger.info('hello')
print(handler.level)
""",
    """
from email.message import EmailMessage
import pickle
m = EmailMessage()
m['Subject'] = 'hi'
m.set_content('body')
for proto in range(6):
    m2 = pickle.loads(pickle.dumps(m, protocol=proto))
    print(proto, type(m2).__name__, m2['Subject'],
          m2.get_content().strip())
from email.policy import EmailPolicy
policy = EmailPolicy()
for proto in range(6):
    print('policy', proto,
          type(pickle.loads(pickle.dumps(
              policy, protocol=proto))).__name__)
""",
    """
import unittest, io
def setUpModule(): print('setUpModule')
def tearDownModule(): print('tearDownModule')
class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        print('setUpClass')
        cls.addClassCleanup(lambda: print('class cleanup'))
    @classmethod
    def tearDownClass(cls): print('tearDownClass')
    def setUp(self):
        print('setup')
        self.addCleanup(lambda: print('cleanup'))
    def tearDown(self): print('teardown')
    def test_a(self):
        self.assertEqual(1, 1)
        with self.subTest(i=1):
            self.assertTrue(True)
        print('a body')
    def test_b(self): self.assertEqual(1, 2, 'one is not two')
    def test_c(self): raise RuntimeError('boom')
    @unittest.skip('later')
    def test_d(self): print('never')
    @unittest.expectedFailure
    def test_e(self): self.fail('expected')
    @unittest.expectedFailure
    def test_f(self): pass
    def test_g(self):
        with self.subTest(x=1):
            self.assertEqual(1, 2)
        print('g end')
loader = unittest.TestLoader()
suite = loader.loadTestsFromTestCase(T)
print('count', suite.countTestCases())
stream = io.StringIO()
result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
print('run', result.testsRun, len(result.failures),
      len(result.errors), len(result.skipped),
      len(result.expectedFailures),
      len(result.unexpectedSuccesses), result.wasSuccessful())
for line in stream.getvalue().splitlines():
    if '...' in line or line.startswith(('FAIL:', 'ERROR:',
                                         'UNEXPECTED')):
        print(line)
for test, tb in result.failures + result.errors:
    print(test.id(), tb.strip().splitlines()[-1])
""",
    """
import unittest, warnings
class MyFail(AssertionError): pass
class MySkip(unittest.SkipTest): pass
class MyError(Exception): pass
class MyWarn(UserWarning): pass
class T(unittest.TestCase):
    failureException = MyFail
    def test_assert(self): self.assertEqual(1, 2)
    def test_manual(self): raise MyFail('manual')
    def test_skip(self): raise MySkip('custom skip')
    def test_raises(self):
        with self.assertRaises(MyError) as cm:
            raise MyError('hi')
        print('caught', str(cm.exception))
        with self.assertRaisesRegex(MyError, 'h.'):
            raise MyError('hi')
    def test_warns(self):
        with self.assertWarns(MyWarn):
            warnings.warn('careful', MyWarn)
        with self.assertWarnsRegex(MyWarn, 'care'):
            warnings.warn('careful', MyWarn)
    @unittest.expectedFailure
    def test_xfail(self): self.assertEqual(1, 2)
@unittest.skip('class skip')
class S(unittest.TestCase):
    def test_x(self): print('never x')
@unittest.expectedFailure
class X(unittest.TestCase):
    def test_y(self): self.fail('xfail class')
    def test_z(self): pass
loader = unittest.TestLoader()
for cls in (T, S, X):
    result = unittest.TestResult()
    loader.loadTestsFromTestCase(cls).run(result)
    print(cls.__name__, result.testsRun,
          len(result.failures), len(result.errors),
          [reason for _test, reason in result.skipped],
          len(result.expectedFailures),
          len(result.unexpectedSuccesses))
""",
    """
import unittest, io, sys
class T(unittest.TestCase):
    def test_a(self): print('body a')
    def test_b(self): self.assertEqual(1, 2)
loader = unittest.TestLoader()
print('module', loader.loadTestsFromModule(
    sys.modules['__main__']).countTestCases())
print('name', loader.loadTestsFromName(
    'T.test_a', sys.modules['__main__']).countTestCases())
print('name2', loader.loadTestsFromName(
    'T', sys.modules['__main__']).countTestCases())
bad = loader.loadTestsFromName(
    'NoSuch', sys.modules['__main__'])
result = unittest.TestResult()
bad.run(result)
print('bad', result.testsRun, len(result.errors),
      result.errors[0][1].strip().splitlines()[-1])
prog = unittest.main(
    argv=['prog', 'T.test_a'], exit=False,
    testRunner=unittest.TextTestRunner(stream=io.StringIO()))
print('main', prog.result.testsRun,
      prog.result.wasSuccessful())
prog = unittest.main(
    argv=['prog', '-k', 'test_a'], exit=False,
    testRunner=unittest.TextTestRunner(stream=io.StringIO()))
print('main k', prog.result.testsRun)
""",
    """
import unittest, asyncio
class A(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await asyncio.sleep(0)
        print('async setup')
    async def test_async(self):
        await asyncio.sleep(0)
        self.assertEqual(1, 1)
        print('async body')
    async def test_async_fail(self):
        await asyncio.sleep(0)
        self.assertEqual(1, 2)
    async def asyncTearDown(self):
        await asyncio.sleep(0)
        print('async teardown')
loader = unittest.TestLoader()
result = unittest.TestResult()
loader.loadTestsFromTestCase(A).run(result)
print('async', result.testsRun, len(result.failures),
      len(result.errors))
def check(): print('function body')
case = unittest.FunctionTestCase(
    check, setUp=lambda: print('ftc setup'),
    tearDown=lambda: print('ftc teardown'))
suite = unittest.TestSuite()
suite.addTest(case)
suite.addTests([unittest.FunctionTestCase(check)])
print('suite count', suite.countTestCases())
result = unittest.TestResult()
suite.run(result)
print('ftc', result.testsRun, result.wasSuccessful())
""",
    """
import unittest, tempfile, os
with tempfile.TemporaryDirectory() as tmp:
    with open(os.path.join(tmp, 'test_alpha.py'), 'w') as f:
        f.write('import unittest\\n'
                'class Alpha(unittest.TestCase):\\n'
                '    def test_a(self): pass\\n'
                '    def test_b(self):'
                ' self.assertEqual(1, 2)\\n')
    with open(os.path.join(tmp, 'test_broken.py'), 'w') as f:
        f.write("raise RuntimeError('import boom')\\n")
    os.mkdir(os.path.join(tmp, 'pkg'))
    with open(os.path.join(tmp, 'pkg', '__init__.py'),
              'w') as f:
        f.write('')
    with open(os.path.join(tmp, 'pkg', 'test_beta.py'),
              'w') as f:
        f.write('import unittest\\n'
                'class Beta(unittest.TestCase):\\n'
                '    def test_c(self): pass\\n')
    loader = unittest.TestLoader()
    suite = loader.discover(tmp)
    print('discover', suite.countTestCases())
    result = unittest.TestResult()
    suite.run(result)
    print('run', result.testsRun, len(result.failures),
          len(result.errors), len(loader.errors))
    for _test, tb in result.errors:
        print('err', tb.strip().splitlines()[-1])
""",
    """
from unittest import mock
class Greeter:
    def greet(self, name='x'):
        return 'hi ' + name
m = mock.MagicMock(spec=Greeter)
print('spec', hasattr(m, 'greet'), hasattr(m, 'nope'))
m.greet.return_value = 'yo'
print(m.greet(), isinstance(m, Greeter))
def compute(): return 1
with mock.patch('__main__.compute', return_value=7):
    print('patched', compute())
print('restored', compute())
with mock.patch.object(Greeter, 'greet',
                       return_value='patched') as p:
    print(Greeter().greet(), p.called)
print(Greeter().greet())
with mock.patch.multiple('__main__', compute=mock.DEFAULT):
    print('multiple', type(compute()).__name__)
print('multiple restored', compute())
auto = mock.create_autospec(compute)
print('autospec', type(auto()).__name__)
try:
    auto(1, 2)
except TypeError as e:
    print('autospec TypeError')
with mock.patch('__main__.compute', autospec=True) as p:
    print('patch autospec', type(p()).__name__)
""",
    '''
"""Module docs.

>>> 1 + 1
2
>>> x = 5
>>> x * 2
10
"""
import doctest, sys, io, contextlib
def add(a, b):
    """Add.

    >>> add(2, 3)
    5
    >>> add(2, 2)
    5
    """
    return a + b
class Greeter:
    """Greeter.

    >>> Greeter().greet()
    'hi'
    """
    def greet(self):
        """Greet.

        >>> Greeter().greet()
        'hi'
        """
        return 'hi'
__test__ = {'extra': '>>> 3 * 3\\n9\\n'}
with contextlib.redirect_stdout(io.StringIO()):
    first = doctest.testmod(verbose=False, report=False)
    second = doctest.testmod(sys.modules['__main__'],
                             verbose=False, report=False)
print(first)
print(second)
tests = doctest.DocTestFinder().find(sys.modules['__main__'])
print([(t.name, len(t.examples), t.lineno) for t in tests])
''',
    """
import doctest
def f():
    '''
    >>> list(range(3))  # doctest: +ELLIPSIS
    [0, ..., 2]
    >>> 1 / 0
    Traceback (most recent call last):
    ...
    ZeroDivisionError: division by zero
    >>> raise KeyError('k')  # doctest: +IGNORE_EXCEPTION_DETAIL
    Traceback (most recent call last):
    ...
    KeyError: 'other'
    >>> print('skipped')  # doctest: +SKIP
    never
    >>> y
    42
    '''
print(doctest.testmod(verbose=False, report=False,
                      extraglobs={'y': 42}))
test = doctest.DocTestParser().get_doctest(
    '>>> 1\\n2\\n', {}, 'foo', 'foo.py', 0)
try:
    doctest.DebugRunner(verbose=False).run(test)
except doctest.DocTestFailure as e:
    print('debug failure', e.example.want.strip(),
          e.got.strip())
test = doctest.DocTestParser().get_doctest(
    ">>> raise KeyError('k')\\n", {}, 'foo', 'foo.py', 0)
try:
    doctest.DebugRunner(verbose=False).run(test)
except doctest.UnexpectedException as e:
    print('debug unexpected', type(e.exc_info[1]).__name__)
""",
    """
import doctest, unittest, tempfile, os, sys, io, contextlib
def add(a, b):
    '''
    >>> add(2, 3)
    5
    '''
    return a + b
suite = doctest.DocTestSuite(sys.modules['__main__'])
print('suite', suite.countTestCases(),
      [case.id() for case in suite])
result = unittest.TestResult()
suite.run(result)
print('suite run', result.testsRun, result.wasSuccessful())
with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, 'examples.txt')
    with open(path, 'w') as handle:
        handle.write('>>> 2 + 2\\n4\\n'
                     '>>> print("hello   world")\\n'
                     'hello world\\n')
    with contextlib.redirect_stdout(io.StringIO()):
        first = doctest.testfile(
            path, module_relative=False, verbose=False,
            report=False)
        second = doctest.testfile(
            path, module_relative=False, verbose=False,
            report=False,
            optionflags=doctest.NORMALIZE_WHITESPACE)
    print(first)
    print(second)
    fsuite = doctest.DocFileSuite(
        path, module_relative=False,
        optionflags=doctest.NORMALIZE_WHITESPACE)
    print('file suite', fsuite.countTestCases())
    fresult = unittest.TestResult()
    fsuite.run(fresult)
    print('file run', fresult.testsRun,
          fresult.wasSuccessful())
""",
    """
import doctest, io, contextlib
def add(a, b):
    '''
    >>> add(2, 3)
    5
    >>> add(2, 2)
    5
    '''
    return a + b
buffer = io.StringIO()
with contextlib.redirect_stdout(buffer):
    doctest.run_docstring_examples(
        add, {'add': add}, verbose=True, name='add')
for line in buffer.getvalue().splitlines():
    if line.startswith('File '):
        print('File ...' + line[line.index(','):])
    else:
        print(line)
""",
    """
import unittest, contextlib
events = []
def load_tests(loader, tests, pattern):
    print('load_tests', tests.countTestCases(), pattern)
    suite = unittest.TestSuite()
    suite.addTest(unittest.FunctionTestCase(
        lambda: events.append('ran')))
    return suite
class T(unittest.TestCase):
    def test_a(self): pass
loader = unittest.TestLoader()
import sys
suite = loader.loadTestsFromModule(sys.modules['__main__'])
print('count', suite.countTestCases())
result = unittest.TestResult()
suite.run(result)
print('run', result.testsRun, events)
class C(unittest.TestCase):
    def test_context(self):
        cm = self.enterContext(
            contextlib.closing(
                type('R', (), {
                    'close': lambda self: events.append(
                        'closed')})()))
        print('inside')
result = unittest.TestResult()
loader.loadTestsFromTestCase(C).run(result)
print('context', result.testsRun, events)
""",
    """
import unittest
from unittest import mock
class Service:
    def fetch(self, key, default=None):
        return default
with mock.patch('__main__.Service', autospec=True) as cls:
    print('autospec class', hasattr(cls, 'fetch'),
          hasattr(cls, 'nope'))
with mock.patch('__main__.Service', spec=True) as cls:
    print('spec class', hasattr(cls, 'fetch'),
          hasattr(cls, 'nope'))
m = mock.Mock(spec=['a', 'b'])
print('list spec', hasattr(m, 'a'), hasattr(m, 'c'))
m2 = mock.MagicMock()
m2.configure_mock(**{'method.return_value': 3})
print(m2.method())
print(mock.call(1, x=2), mock.ANY == 5)
""",
    """
import re, types
def norm(text):
    return re.sub(r'0x[0-9a-f]+', '0xADDR', text)
class C:
    def m(self, x=1):
        return x
    def __repr__(self):
        return 'C()'
c = C()
print(norm(repr(c.m)), norm(repr(C.m)))
print(c.m == c.m, hash(c.m) == hash(c.m), c.m == C().m)
print(type(c.m) is types.MethodType, type(C.m) is types.FunctionType)
print(c.m.__self__ is c, c.m.__func__ is C.m, c.m.__name__,
      c.m.__qualname__)
import inspect
print(inspect.ismethod(c.m), inspect.isfunction(C.m),
      inspect.isroutine(c.m), inspect.isbuiltin(c.m))
""",
    """
import re
from dataclasses import dataclass
def norm(text):
    return re.sub(r'0x[0-9a-f]+', '0xADDR', text)
class C:
    @classmethod
    def cm(cls):
        return cls.__name__
    @staticmethod
    def sm():
        return 'sm'
    def __repr__(self):
        return 'C()'
c = C()
print(norm(repr(c.cm)), norm(repr(C.cm)), c.cm == C.cm,
      hash(c.cm) == hash(C.cm))
print(norm(repr(c.sm)), norm(repr(C.sm)), c.sm is C.sm)
@dataclass
class Point:
    x: int = 0
    y: int = 0
p = Point(1, 2)
print(norm(repr(p.__repr__)), p.__repr__ == p.__repr__)
""",
    """
import re, types, inspect
from collections import Counter
def norm(text):
    return re.sub(r'0x[0-9a-f]+', '0xADDR', text)
class MyList(list):
    pass
class MyDict(dict):
    pass
ml = MyList([1])
mc = Counter('aab')
print(norm(repr(ml.append)), ml.append.__qualname__,
      ml.append.__self__ is ml)
print(norm(repr(mc.most_common)), mc.most_common.__qualname__)
print(norm(repr(ml.__len__)), norm(repr(ml.__getitem__)))
print(type(ml.append) is types.BuiltinMethodType,
      type(ml.__len__) is types.MethodWrapperType,
      type(mc.most_common) is types.MethodType)
print(norm(repr(MyDict.fromkeys)), norm(repr(object.__init__)),
      norm(repr(MyList.__init__)))
print(norm(repr(object.__dir__)), norm(repr(ml.__dir__)),
      norm(repr(MyList.mro)))
print(inspect.isbuiltin(ml.append), inspect.ismethod(mc.most_common),
      inspect.isroutine(ml.__len__))
""",
    """
import re, weakref, gc
def norm(text):
    return re.sub(r'0x[0-9a-f]+', '0xADDR', text)
class C:
    def m(self):
        return 42
c = C()
wm = weakref.WeakMethod(c.m)
print(wm() == c.m, wm()(), norm(repr(wm)))
print(weakref.WeakMethod(c.m) == wm,
      hash(weakref.WeakMethod(c.m)) == hash(wm))
print(weakref.getweakrefcount(c) >= 1)
events = []
wm2 = weakref.WeakMethod(c.m, lambda ref: events.append('dead'))
saved_hash = hash(wm)
del c
gc.collect()
print(wm(), wm2(), events, hash(wm) == saved_hash, wm == wm)
print(norm(repr(wm)))
""",
    """
import weakref
class C:
    def m(self):
        return 1
    @classmethod
    def cm(cls):
        return cls.__name__
def fn():
    pass
for bad in (fn, C.m, [].append, C()):
    try:
        weakref.WeakMethod(bad)
    except TypeError as e:
        print('TypeError', e)
wm = weakref.WeakMethod(C().cm)
print(wm()(), wm() == C.cm)
from collections import Counter
mc = Counter('ab')
wm2 = weakref.WeakMethod(mc.most_common)
print(wm2() == mc.most_common, wm2()(1))
print(issubclass(weakref.WeakMethod, weakref.ref))
""",
    """
import re, weakref, gc
def norm(text):
    return re.sub(r'0x[0-9a-f]+', '0xADDR', text)
class E:
    x = 5
    def m(self):
        return self.x
    def __str__(self):
        return 'str-E'
e = E()
p = weakref.proxy(e)
print(p.x, p.m(), norm(repr(p)), str(p), type(p).__name__)
print(isinstance(p, E), isinstance(p, weakref.ProxyType),
      callable(p))
del e
gc.collect()
print(norm(repr(p)), type(p).__name__, callable(p))
try:
    p.x
except ReferenceError as err:
    print('ReferenceError', err)
""",
    """
import weakref, gc
class A:
    def __call__(self):
        return 'called'
    def __hash__(self):
        return 7
a = A()
p = weakref.proxy(a)
print(p(), type(p).__name__, callable(p),
      isinstance(p, weakref.CallableProxyType))
try:
    hash(p)
except TypeError as e:
    print('TypeError', e)
class MyList(list):
    pass
ml = MyList([1, 2])
pl = weakref.proxy(ml)
print(len(pl), pl[0], list(pl), type(pl).__name__)
try:
    pl()
except TypeError as e:
    print('TypeError', e)
del a
gc.collect()
print(type(p).__name__, callable(p))
""",
    """
import statistics
class Num:
    def __init__(self, v):
        self.v = v
    def __lt__(self, other):
        return self.v < other.v
    def __add__(self, other):
        return Num(self.v + other.v)
    def __truediv__(self, other):
        return self.v / other
    def __repr__(self):
        return 'Num(%r)' % self.v
data = [Num(3), Num(1), Num(2)]
print(statistics.median(data), statistics.median_low(data),
      statistics.median_high(data))
print(statistics.mode([Num(1), Num(1), Num(2)]))
class Weird:
    pass
for func in (statistics.median, statistics.quantiles):
    try:
        func([Weird(), Weird()])
    except TypeError as e:
        print(func.__name__, 'TypeError', e)
print(statistics.median([1, 2, 3]), statistics.quantiles([1, 2, 3, 4]))
""",
    """
import statistics
class Num:
    pass
class Floaty:
    def __float__(self):
        return 2.5
for func in (statistics.fmean, statistics.geometric_mean):
    try:
        func([Num()])
    except TypeError as e:
        print(func.__name__, 'TypeError', e)
    try:
        func(['x'])
    except TypeError as e:
        print(func.__name__, 'TypeError', e)
print(statistics.fmean([Floaty(), 1.5]),
      statistics.geometric_mean([4, 9]))
class MyFloat(float):
    pass
print(statistics.fmean([MyFloat(2), 4]),
      statistics.median([MyFloat(3), MyFloat(1)]))
""",
    """
class Num:
    pass
n = Num()
try:
    n += 1
except TypeError as e:
    print('TypeError', e)
try:
    n ** 2
except TypeError as e:
    print('TypeError', e)
try:
    divmod(n, 2)
except TypeError as e:
    print('TypeError', e)
class Base:
    def __add__(self, other):
        return 'base add'
class Sub(Base):
    def __radd__(self, other):
        return 'sub radd'
print(Base() + Sub(), Sub() + Base())
calls = []
class Declines:
    def __add__(self, other):
        calls.append('add')
        return NotImplemented
    def __radd__(self, other):
        calls.append('radd')
        return NotImplemented
try:
    Declines() + Declines()
except TypeError as e:
    print('TypeError', e, calls)
""",
    """
class Cmp:
    def __init__(self, result):
        self.result = result
    def __lt__(self, other):
        return self.result
    def __eq__(self, other):
        return self.result
print(Cmp('yes') < 1, Cmp(0) < 1, Cmp('eq') == 1)
print(Cmp('a') < 1 < 2, Cmp('') < 1 < 2, 1 < 2 < 3)
class Ne:
    def __eq__(self, other):
        return NotImplemented
print(Ne() != Ne(), Ne() == Ne())
class Plain:
    pass
print(Plain() == Plain(), Plain() != Plain())
""",
    # generator/coroutine/async-generator introspection (v0.54)
    """
def inner():
    yield 1
    yield 2
    return 9
def outer():
    result = yield from inner()
    yield result
g = outer()
print(g.gi_yieldfrom)
print(next(g), type(g.gi_yieldfrom).__name__,
      g.gi_yieldfrom.gi_code.co_name, g.gi_yieldfrom.__qualname__)
print(next(g), g.gi_yieldfrom is not None)
print(next(g), g.gi_yieldfrom)
class It:
    def __iter__(self):
        return self
    def __next__(self):
        if getattr(self, 'n', 0):
            raise StopIteration(5)
        self.n = 1
        return 7
it = It()
def outer2():
    yield from it
g2 = outer2()
print(next(g2), g2.gi_yieldfrom is it)
g2.close()
print(g2.gi_yieldfrom)
def outer3():
    yield from [10, 20]
g3 = outer3()
print(next(g3), type(g3.gi_yieldfrom).__name__)
print(list(g3), g3.gi_yieldfrom)
""",
    """
import types, asyncio
def gen():
    yield 1
async def coro():
    return 1
async def agen():
    yield 1
g, c, ag = gen(), coro(), agen()
for obj in (g, c, ag):
    print(type(obj).__name__, type(obj).__module__,
          obj.__class__.__name__, obj.__name__, obj.__qualname__,
          repr(obj).split(' at ')[0])
print(isinstance(g, types.GeneratorType),
      isinstance(c, types.CoroutineType),
      isinstance(ag, types.AsyncGeneratorType),
      type(g) is types.GeneratorType,
      type(c) is types.CoroutineType,
      type(ag) is types.AsyncGeneratorType)
print(dir(g))
print(dir(c))
print(dir(ag))
ge = (x for x in [1])
print(type(ge).__name__, ge.__name__, ge.__qualname__,
      repr(ge).split(' at ')[0])
def outer():
    def inner_gen():
        yield 1
    async def inner_coro():
        return 1
    return inner_gen(), inner_coro()
ig, ic = outer()
print(ig.__name__, ig.__qualname__, ic.__name__, ic.__qualname__,
      repr(ig).split(' at ')[0])
ic.close()
c.close()
asyncio.run(ag.aclose())
""",
    """
import asyncio
def gen():
    yield 1
async def coro():
    await asyncio.sleep(0)
    return 1
async def agen():
    yield 1
g, c, ag = gen(), coro(), agen()
print(g.gi_suspended, g.gi_running, c.cr_suspended, c.cr_origin,
      ag.ag_suspended, ag.ag_running)
print(next(g), g.gi_suspended, g.gi_running)
g.close()
print(g.gi_suspended)
print(c.send(None), c.cr_suspended, c.cr_running)
try:
    c.send(None)
except StopIteration as e:
    print('done', e.value, c.cr_suspended)
step = ag.__anext__()
try:
    step.send(None)
except StopIteration as e:
    print('item', e.value, ag.ag_suspended, ag.ag_running)
asyncio.run(ag.aclose())
print(ag.ag_suspended)
holder = {}
def inner():
    print('inside', holder['g'].gi_running,
          holder['g'].gi_suspended,
          holder['g'].gi_yieldfrom is not None)
    yield 1
def outer():
    yield from inner()
holder['g'] = outer()
print(next(holder['g']))
""",
    """
import asyncio, sys
async def leaf():
    await asyncio.sleep(0)
    return 3
async def mid(coro):
    return await coro
leaf_coro = leaf()
c = mid(leaf_coro)
print(c.cr_await)
print(c.send(None), c.cr_await is leaf_coro,
      type(c.cr_await).__name__)
for i in range(5):
    try:
        c.send(None)
    except StopIteration as e:
        print('done', e.value, c.cr_await, leaf_coro.cr_await)
        break
class Aw:
    def __await__(self):
        yield 'waiting'
        return 42
async def useaw(a):
    return await a
c2 = useaw(Aw())
print(c2.send(None), type(c2.cr_await).__name__,
      c2.cr_await.__qualname__)
try:
    c2.send(None)
except StopIteration as e:
    print('done', e.value, c2.cr_await)
sys.set_coroutine_origin_tracking_depth(3)
def make():
    return leaf()
c3 = make()
print(c3.cr_origin[:2])
c3.close()
sys.set_coroutine_origin_tracking_depth(0)
c4 = make()
print(c4.cr_origin)
c4.close()
""",
    """
import asyncio
def gen():
    yield 1
async def coro():
    return 1
async def agen():
    yield 1
for obj in (gen(), coro(), agen()):
    for attr, value in (('__name__', 5), ('__qualname__', None),
                        ('__class__', int), ('custom', 1)):
        try:
            setattr(obj, attr, value)
            print(type(obj).__name__, attr, 'ok')
        except Exception as e:
            print(type(obj).__name__, attr, type(e).__name__, e)
    for attr in ('__name__', 'custom'):
        try:
            delattr(obj, attr)
            print(type(obj).__name__, 'del', attr, 'ok')
        except Exception as e:
            print(type(obj).__name__, 'del', attr,
                  type(e).__name__, e)
    obj.__name__ = 'renamed'
    obj.__qualname__ = 'renamed.qual'
    print(obj.__name__, obj.__qualname__,
          repr(obj).split(' at ')[0])
g, c, ag = gen(), coro(), agen()
for obj, attr in ((g, 'gi_frame'), (g, 'gi_yieldfrom'),
                  (g, 'send'), (c, 'cr_await'), (c, 'close'),
                  (ag, 'ag_frame'), (ag, 'asend')):
    try:
        setattr(obj, attr, None)
    except Exception as e:
        print(type(obj).__name__, attr, type(e).__name__, e)
g.close()
c.close()
asyncio.run(ag.aclose())
""",
    """
import asyncio, copy, pickle, weakref
def gen():
    yield 1
async def coro():
    return 1
async def agen():
    yield 1
for obj in (gen(), coro(), agen()):
    print(type(obj).__name__, obj.__getstate__(),
          weakref.ref(obj)() is obj, obj.__doc__)
    for func in (copy.copy, pickle.dumps):
        try:
            func(obj)
        except TypeError as e:
            print(func.__name__, e)
    try:
        obj.__reduce_ex__(4)
    except TypeError as e:
        print('reduce_ex', e)
ag = agen()
for label, step in (('anext', ag.__anext__()),
                    ('asend', ag.asend(None)),
                    ('athrow', ag.athrow(ValueError)),
                    ('aclose', ag.aclose())):
    print(label, type(step).__name__, type(step).__module__,
          repr(step).split(' at ')[0],
          isinstance(step, type(step)), dir(step))
    step.close()
asyncio.run(ag.aclose())
""",
    """
import types, asyncio
def gen():
    yield 1
async def coro():
    return 1
async def agen():
    yield 1
g, c, ag = gen(), coro(), agen()
for obj in (g, c, ag):
    try:
        obj + 1
    except TypeError as e:
        print(e)
    try:
        len(obj)
    except TypeError as e:
        print(e)
    try:
        obj.nonexistent_attr_xyz
    except AttributeError as e:
        print(e)
    try:
        obj._executor
    except AttributeError as e:
        print(e)
match g:
    case types.GeneratorType():
        print('match gen')
    case _:
        print('no match')
match c:
    case types.CoroutineType():
        print('match coro')
    case _:
        print('no match')
print(type(g.send).__name__, repr(g.send).split(' of ')[0],
      type(g.__dir__).__name__, type(g.__repr__).__name__,
      type(ag.__anext__).__name__, type(ag.aclose).__name__)
print(g.__dir__() == dir(g), g.send == g.send, hash(g.send) == hash(g.send))
g.close()
c.close()
asyncio.run(ag.aclose())
""",
    """
def delegate():
    try:
        yield 'ready'
    except ValueError:
        yield 'caught'
    return 'ret'
def outer():
    result = yield from delegate()
    yield result
g = outer()
print(next(g), g.gi_yieldfrom.__qualname__)
print(g.throw(ValueError), g.gi_yieldfrom is not None)
print(next(g), g.gi_yieldfrom)
closed = []
class Closable:
    def __iter__(self):
        return self
    def __next__(self):
        return 'item'
    def close(self):
        closed.append(True)
def outer2():
    yield from Closable()
g2 = outer2()
print(next(g2), type(g2.gi_yieldfrom).__name__)
g2.close()
print(closed, g2.gi_yieldfrom)
def echo():
    received = yield 'first'
    yield received
def outer3():
    yield from echo()
g3 = outer3()
print(next(g3), g3.send('sent'), g3.gi_yieldfrom.__qualname__)
""",

    # never-awaited coroutine warning (v0.55)
    """
import warnings
async def foo():
    return 1
with warnings.catch_warnings(record=True) as w:
    warnings.simplefilter('always')
    c = foo()
    del c
    c = foo(); c.close(); del c
    c = foo()
    try:
        c.send(1)
    except TypeError as e:
        print('bad send', e)
    del c
    c = foo(); c.__qualname__ = 'renamed'; del c
    lst = [foo()]; lst.clear()
    foo()
    print([(x.category.__name__, str(x.message), x.filename,
            x.lineno) for x in w])
""",
    # dropping started generator/coroutine closes it (v0.55)
    """
import gc, warnings
warnings.simplefilter('ignore')
def gen():
    try:
        yield 1
    finally:
        print('gen finally')
g = gen(); print(next(g)); del g
print('after gen')
def inner():
    try:
        yield 1
    finally:
        print('inner finally')
def outer():
    try:
        yield from inner()
    finally:
        print('outer finally')
g = outer(); print(next(g)); del g
class Y:
    def __await__(self):
        yield 42
async def coro():
    try:
        await Y()
    finally:
        print('coro finally')
c = coro(); print(c.send(None)); del c
print('after coro')
lst = [gen()]
print(next(lst[0]))
lst.append(lst)
del lst
gc.collect()
print('after cycle')
""",
    # throw() deprecation warning and normalization (v0.55)
    """
import warnings
def gen():
    try:
        yield 1
    except BaseException as e:
        yield (type(e).__name__, e.args)
def show(label, fn):
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        try:
            print(label, fn())
        except BaseException as e:
            print(label, type(e).__name__, e)
        print(' warnings', [(x.category.__name__, x.lineno)
                             for x in w])
g = gen(); next(g)
show('two-arg', lambda: g.throw(ValueError, 'msg'))
g = gen(); next(g)
show('tuple value', lambda: g.throw(ValueError, ('a', 'b')))
g = gen(); next(g)
show('instance as value', lambda: g.throw(ValueError, KeyError('k')))
g = gen(); next(g)
show('bad tb', lambda: g.throw(ValueError, 'msg', 'tb'))
print('still open', g.gi_frame is not None)
show('instance separate', lambda: g.throw(ValueError('i'), 'msg'))
show('bad type', lambda: g.throw('x'))
show('none', lambda: g.throw(None))
show('count 0', lambda: g.throw())
show('count 4', lambda: g.throw(1, 2, 3, 4))
show('close', lambda: g.close())
""",
    # athrow() warning timing and step consumption (v0.55)
    """
import warnings
async def agen():
    try:
        yield 1
    except ValueError:
        yield 2
def show(label, fn):
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        try:
            r = fn()
            print(label, type(r).__name__
                  if type(r).__name__.startswith('async_')
                  else r)
        except BaseException as e:
            print(label, type(e).__name__, e)
        print(' warnings', [(x.category.__name__, x.lineno)
                             for x in w])
a = agen()
show('athrow create', lambda: a.athrow(ValueError, 'msg'))
s = a.athrow(ValueError, 'msg')
show('athrow send', lambda: s.send(None))
a = agen()
s = a.aclose()
show('aclose step bad throw', lambda: s.throw('bad'))
show('aclose step send', lambda: s.send(None))
a = agen()
s = a.__anext__()
show('anext step bad throw', lambda: s.throw('bad'))
show('anext step send', lambda: s.send(None))
""",
    # reentrant drive from inside the body (v0.55)
    """
def gen():
    try:
        g.send(None)
    except ValueError as e:
        print('gen reentrant', e)
    yield 1
g = gen()
print(next(g))
g.close()
async def coro():
    try:
        c.send(None)
    except ValueError as e:
        print('coro reentrant', e)
    return 3
c = coro()
try:
    c.send(None)
except StopIteration as e:
    print('coro done', e.value)
""",
    # method argument errors (v0.55)
    """
import warnings
warnings.simplefilter('ignore')
def gen():
    yield 1
async def coro():
    return 1
async def agen():
    yield 1
g, c, a = gen(), coro(), agen()
step = a.__anext__()
wrapper = c.__await__()
objs = [('gen', g), ('coro', c), ('wrapper', wrapper),
        ('agen', a), ('step', step)]
for label, obj in objs:
    for name in ('send', 'throw', 'close', 'asend', 'athrow',
                 'aclose'):
        fn = getattr(obj, name, None)
        if fn is None:
            continue
        for args, kwargs in [((), {}), ((1, 2), {}),
                             ((), {'x': 1})]:
            if label == 'agen' and name == 'athrow' and kwargs:
                continue
            try:
                r = fn(*args, **kwargs)
                print(label, name, args, kwargs, '->',
                      type(r).__name__)
            except BaseException as e:
                print(label, name, args, kwargs,
                      type(e).__name__, e)
try:
    a.athrow(x=1)
except TypeError as e:
    print('agen athrow kwargs', e)
g.close(); c.close()
try:
    a.aclose().send(None)
except StopIteration:
    pass
""",
    # unbound descriptor calls (v0.55)
    """
import types, warnings
warnings.simplefilter('ignore')
def gen():
    yield 1
async def coro():
    return 1
async def agen():
    yield 1
g, c, a = gen(), coro(), agen()
print(types.GeneratorType.send(g, None))
print(types.CoroutineType.close(c))
print(type(a.aclose()).__name__)
for fn, args in [
        (types.GeneratorType.send, ()),
        (types.GeneratorType.send, (1, None)),
        (types.GeneratorType.send, (c, None)),
        (types.CoroutineType.send, (g, None)),
        (types.AsyncGeneratorType.asend, (g, None)),
        (list.append, ())]:
    try:
        print(fn(*args))
    except BaseException as e:
        print(type(e).__name__, e)
g.close()
try:
    a.aclose().send(None)
except StopIteration:
    pass
""",
    # coroutine_wrapper and anext_awaitable (v0.55)
    """
import warnings
warnings.simplefilter('ignore')
async def coro():
    return 5
c = coro()
w = c.__await__()
print(type(w).__name__, repr(w).split(' at ')[0], dir(w))
print(iter(w) is w)
try:
    w.send(1)
except TypeError as e:
    print('wrapper bad send', e)
try:
    print(w.send(None))
except StopIteration as e:
    print('wrapper done', e.value)
try:
    list(w)
except RuntimeError as e:
    print('wrapper reuse', e)
c = coro()
w = c.__await__()
w.close()
print('closed unstarted', c.cr_frame)
async def agen():
    yield 1
a = agen()
s = anext(a, 'default')
print(type(s).__name__, repr(s).split(' at ')[0],
      s.__await__() is s, iter(s) is s)
try:
    print(s.send(None))
except StopIteration as e:
    print('anext done', e.value)
s = anext(a, 'default')
try:
    print(s.send(None))
except StopIteration as e:
    print('anext default', e.value)
""",
    # iteration protocol messages (v0.55)
    """
import warnings
warnings.simplefilter('ignore')
def gen():
    yield 1
async def coro():
    return 1
async def agen():
    yield 1
g, c, a = gen(), coro(), agen()
for label, fn in [('iter coro', lambda: iter(c)),
                  ('next coro', lambda: next(c)),
                  ('iter agen', lambda: iter(a)),
                  ('next agen', lambda: next(a)),
                  ('aiter gen', lambda: aiter(g)),
                  ('anext gen', lambda: anext(g)),
                  ('aiter coro', lambda: aiter(c))]:
    try:
        print(label, fn())
    except BaseException as e:
        print(label, type(e).__name__, e)
g.close(); c.close()
try:
    a.aclose().send(None)
except StopIteration:
    pass
""",
    # invalid escape sequence SyntaxWarning (v0.56)
    """
import warnings
def show(label, src):
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        ns = {}
        exec(compile(src, 'mod.py', 'exec'), ns)
        print(label, [(x.category.__name__, str(x.message),
                       x.filename, x.lineno) for x in w],
              repr(ns.get('x')))
show('str', "x='\\\\d'")
show('bytes', "x=b'\\\\d'")
show('each literal', "x='\\\\d' '\\\\w'")
show('one per literal', "x='\\\\d\\\\w\\\\s'")
show('triple line', "x='''a\\n\\\\d'''")
show('raw', "x=r'\\\\d'")
show('raw bytes', "x=rb'\\\\d'")
show('in function', "def f():\\n    return '\\\\d'\\nx=f()")
show('docstring', "'''doc \\\\d'''\\nx=1")
show('non-ascii', "x='\\\\é'")
""",
    # octal escapes and valid escapes (v0.56)
    """
import warnings
def show(label, src):
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        ns = {}
        exec(compile(src, '<string>', 'exec'), ns)
        print(label, [str(x.message) for x in w],
              repr(ns.get('x')))
show('octal warn', "x='\\\\777'")
show('octal 400', "x='\\\\400'")
show('octal bytes', "x=b'\\\\777'")
show('octal ok', "x='\\\\377\\\\101\\\\1\\\\0'")
show('valid', "x='\\\\n\\\\t\\\\\\\\\\\\'\\\\x41\\\\u0042\\\\N{BULLET}'")
show('bytes valid', "x=b'\\\\n\\\\x41\\\\101'")
show('bytes unicode escape', "x=b'\\\\u0041'")
show('eight nine', "x='\\\\8\\\\9'")
show('continuation', "x='a\\\\\\n\\\\d'")
""",
    # f-string escape warnings (v0.56)
    """
import warnings
def show(label, src):
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        ns = {}
        exec(compile(src, '<string>', 'exec'), ns)
        print(label, [(str(x.message), x.lineno) for x in w],
              repr(ns.get('x')))
show('parts', "x=f'\\\\d{1}\\\\w'")
show('raw fstring', "x=rf'\\\\d{1}'")
show('raw newline', "x=rf'\\\\n{1}'")
show('nested same quote', "x=f'{'\\\\d'}'")
with warnings.catch_warnings(record=True) as w:
    warnings.simplefilter('always')
    compile("x=f'{1:\\\\d}'", '<string>', 'exec')
    print('format spec', [(str(x.message), x.lineno) for x in w])
show('triple fstring', "x=f'''a\\n\\\\d'''")
show('field is', "y=2\\nx=f'{y is 1}'")
""",
    # "is" with a literal (v0.56)
    """
import warnings
def show(label, src):
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        compile(src, '<string>', 'exec')
        print(label, [(str(x.message), x.lineno) for x in w])
show('int', 'x is 1')
show('left', '1 is x')
show('str', "x is 'a'")
show('bytes', "x is b'a'")
show('float', 'x is 1.5')
show('complex', 'x is 1j')
show('tuple', 'x is (1, 2)')
show('empty tuple', 'x is ()')
show('negative', 'x is -1')
show('plus', 'x is +1')
show('paren', 'x is ((1))')
show('concat', "x is 'a' 'b'")
show('folded', 'x is 1 + 2')
show('none true ellipsis', 'x is None or x is True or x is ...')
show('list set dict', 'x is [1] or x is {1} or x is {1: 2}')
show('fstring', "x is f'a'")
show('tuple of names', 'x is (y, z)')
show('dead code', 'if False:\\n    x is 1')
""",
    # "is not", not-flip and chained comparisons (v0.56)
    """
import warnings
def show(label, src):
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        compile(src, '<string>', 'exec')
        print(label, [str(x.message) for x in w])
show('is not', 'x is not 1')
show('is not negative', 'x is not -1')
show('not is', 'not x is 1')
show('not is not', 'not (x is not 1)')
show('double not', 'not not x is 1')
show('chained', 'x is 1 is y')
show('chained both', '1 is x is 2')
show('mixed chain', 'x == 1 is y')
show('two compares', 'x is 1 and y is 2')
show('inner first pair', '(x is 1) is 2')
""",
    # assert tuple warning (v0.56)
    """
import warnings
def show(label, src):
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        compile(src, '<string>', 'exec')
        print(label, [(str(x.message), x.lineno) for x in w])
show('tuple msg', "assert (1, 'msg')")
show('one tuple', 'assert (1,)')
show('tuple with msg', "assert (1, 2), 'msg'")
show('double parens', 'assert ((1, 2))')
show('empty', 'assert ()')
show('name', 'assert x')
show('single', 'assert (1)')
show('compare', 'assert (1, 2) == x')
show('in function', 'def f():\\n    assert (1, 2)')
show('inner warnings', 'assert (x is 1, 2)')
""",
    # warning order: escapes first, then compiler order (v0.56)
    """
import warnings
def show(label, src):
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        compile(src, '<string>', 'exec')
        print(label, [(str(x.message)[:30], x.lineno)
                      for x in w])
show('escape after is', "y is 1\\nx='\\\\d'")
show('same line', "y is 1; x='\\\\d'")
show('assert then escape', "assert (1, 2)\\nx='\\\\d'")
show('while test twice',
     'while (\\n        x is 1):\\n    y is 2\\nelse:\\n    z is 3')
show('finally twice',
     'try:\\n    x is 1\\nfinally:\\n    y is 2')
show('class body before bases',
     'class C((\\n        x is 1)):\\n    y is 2')
show('try order',
     'try:\\n    x is 1\\nexcept (\\n        y is 2):\\n'
     '    z is 3\\nelse:\\n    w is 4\\nfinally:\\n    v is 5')
""",
    # SyntaxWarning as error: SyntaxError shape (v0.56)
    """
import warnings
def show(label, src):
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        try:
            compile(src, 'f.py', 'exec')
            print(label, 'no error')
        except SyntaxError as e:
            print(label, e.msg, e.filename, e.lineno, e.offset,
                  e.end_lineno, e.end_offset, repr(e.text))
show('escape', "x='\\\\d'")
show('is', 'x is 1')
show('assert', 'assert (1, 2)')
show('triple escape', "x='''a\\n\\\\d'''")
show('fstring escape', "x=f'\\\\d{1}\\\\w'")
show('indented is', 'def f():\\n    x is 1')
""",
    # warning filters (v0.56)
    """
import warnings
with warnings.catch_warnings(record=True) as w:
    warnings.simplefilter('ignore')
    compile("x='\\\\d'", '<string>', 'exec')
    print('ignore', len(w))
with warnings.catch_warnings(record=True) as w:
    compile("x='\\\\d'", '<string>', 'exec')
    compile("x='\\\\d'", '<string>', 'exec')
    print('default twice', len(w))
with warnings.catch_warnings(record=True) as w:
    warnings.filterwarnings('ignore', message='invalid escape.*')
    compile("x='\\\\d'", '<string>', 'exec')
    compile('x is 1', '<string>', 'exec')
    print('message filter', [str(x.message) for x in w])
with warnings.catch_warnings(record=True) as w:
    warnings.simplefilter('always', SyntaxWarning)
    compile("x='\\\\d'", '<string>', 'exec')
    print('category filter', len(w),
          w[0].category is SyntaxWarning)
""",
    # compile/eval/exec filenames, code objects (v0.56)
    """
import warnings
with warnings.catch_warnings(record=True) as w:
    warnings.simplefilter('always')
    code = compile("x='\\\\d'", 'custom.py', 'exec')
    print('compile', [(x.filename, x.lineno) for x in w])
    del w[:]
    ns = {}
    exec(code, ns)
    exec(code, ns)
    print('exec code no rewarn', len(w), repr(ns['x']))
with warnings.catch_warnings(record=True) as w:
    warnings.simplefilter('always')
    print('eval', repr(eval("'\\\\d'")),
          [(x.filename, x.lineno) for x in w])
with warnings.catch_warnings(record=True) as w:
    warnings.simplefilter('always')
    compile(b"x='\\\\d'", 'bytes.py', 'exec')
    print('bytes source', [(x.filename, x.lineno) for x in w])
with warnings.catch_warnings(record=True) as w:
    warnings.simplefilter('always')
    compile('assert (1, 2)', '<string>', 'exec', optimize=1)
    print('optimize assert', [str(x.message) for x in w])
""",
    # tuple indices into a literal (v0.56)
    """
import warnings
def show(label, src):
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        compile(src, '<string>', 'exec')
        print(label, [str(x.message) for x in w])
show('tuple', 'x = (1, 2)[0, 1]')
show('str', "x = 'abc'[0, 1]")
show('list', 'x = [1, 2][0, 1]')
show('set', 'x = {1, 2}[0, 1]')
show('int', 'x = 1[0, 1]')
show('name', 'x = y[0, 1]')
show('dict', 'x = {1: 2}[0, 1]')
show('single index', 'x = (1, 2)[0]')
""",
    # malformed escapes are SyntaxErrors (v0.56)
    """
def show(label, src):
    try:
        compile(src, 'f.py', 'exec')
        print(label, 'no error')
    except SyntaxError as e:
        print(label, e.msg, e.lineno, e.offset, e.end_offset)
show('short hex', "x='\\\\x4'")
show('bad hex', "x='\\\\xzz'")
show('bytes hex', "x=b'\\\\x4'")
show('short unicode', "x='\\\\u12'")
show('unknown name', "x='\\\\N{NOPE}'")
show('bare N', "x='\\\\N'")
show('out of range', "x='\\\\U00110000'")
""",
    # warnings before a later syntax/scope error (v0.56)
    """
import warnings
def show(label, src):
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        try:
            compile(src, '<string>', 'exec')
            print(label, 'no error', [str(x.message) for x in w])
        except SyntaxError as e:
            print(label, e.msg if 'outside' in e.msg
                  else 'invalid syntax',
                  [str(x.message) for x in w])
show('escape then syntax', "x='\\\\d'\\ndef broken(:")
show('syntax then escape', "def broken(:\\nx='\\\\d'")
show('is then syntax', 'x is 1; def broken(:')
show('is then return', 'x is 1\\nreturn')
show('return is', 'return x is 1')
show('escape then return', "x='\\\\d'\\nreturn")
""",
    # tzinfo subclass instances in datetime/time (v0.57)
    """
from datetime import datetime, timedelta, tzinfo, timezone, time, date
class Fixed(tzinfo):
    def utcoffset(self, dt): return timedelta(hours=3, minutes=30)
    def tzname(self, dt): return 'IRST'
    def dst(self, dt): return timedelta(0)
dt = datetime(2027, 1, 2, 12, 0, tzinfo=Fixed())
print(dt.utcoffset(), dt.tzname(), dt.dst())
print(dt.astimezone(timezone.utc).hour, dt.isoformat())
print(datetime(2027, 1, 2, tzinfo=timezone.utc).astimezone(Fixed()).hour)
print(time(12, 0, tzinfo=Fixed()).utcoffset())
f = Fixed()
print(isinstance(f, tzinfo), type(f).__name__, f.utcoffset(None), vars(f))
print(dt.replace(tzinfo=Fixed()).utcoffset())
print(datetime.combine(date(2027, 1, 2), time(12, 0),
                       tzinfo=Fixed()).utcoffset())
print(dt.tzinfo.utcoffset(dt), type(dt.tzinfo).__name__,
      dt.tzinfo is dt.tzinfo)
""",
    # tzinfo subclass state, fromutc, copy/pickle (v0.57)
    """
from datetime import datetime, timedelta, tzinfo, timezone
import copy, pickle
class Fixed(tzinfo):
    def utcoffset(self, dt): return timedelta(hours=3, minutes=30)
    def tzname(self, dt): return 'IRST'
    def dst(self, dt): return timedelta(0)
class Sub(Fixed):
    pass
print(datetime(2027, 1, 2, tzinfo=Sub()).utcoffset())
class WithInit(tzinfo):
    def __init__(self, hours): self.hours = hours
    def utcoffset(self, dt): return timedelta(hours=self.hours)
    def tzname(self, dt): return 'W'
    def dst(self, dt): return timedelta(0)
print(datetime(2027, 1, 2, tzinfo=WithInit(5)).utcoffset())
class NoImpl(tzinfo):
    pass
try:
    print(datetime(2027, 1, 2, tzinfo=NoImpl()).utcoffset())
except NotImplementedError as e:
    print('NotImplementedError', e)
class FromUTC(tzinfo):
    def utcoffset(self, dt): return timedelta(hours=2)
    def tzname(self, dt): return 'F'
    def dst(self, dt): return timedelta(0)
    def fromutc(self, dt):
        print('fromutc called')
        return dt + timedelta(hours=2)
print(datetime(2027, 1, 2, 12,
               tzinfo=timezone.utc).astimezone(FromUTC()))
f = Fixed()
dt = datetime(2027, 1, 2, 12, 0, tzinfo=Fixed())
print(copy.copy(f) is f, type(pickle.loads(pickle.dumps(f))).__name__)
print(datetime(2027, 1, 2,
               tzinfo=pickle.loads(pickle.dumps(f))).utcoffset())
print(pickle.loads(pickle.dumps(dt)).utcoffset())
print(copy.deepcopy(dt).utcoffset(), copy.deepcopy(f).utcoffset(None))
print(copy.copy(dt).utcoffset())
""",
    # __buffer__/__release_buffer__ (v0.57)
    """
class B:
    def __init__(self, data=b'abc'):
        self.data = bytearray(data)
        self.log = []
    def __buffer__(self, flags):
        self.log.append(('buffer', flags))
        return memoryview(self.data)
    def __release_buffer__(self, view):
        self.log.append(('release', type(view).__name__))
b = B()
mv = memoryview(b)
print(mv.tobytes(), mv.format, mv.readonly,
      type(mv).__name__, isinstance(mv, memoryview))
print(b.log)
child = mv[1:]
mv.release()
print('after parent', b.log, child.tobytes())
child.release()
print('after child', b.log)
b2 = B()
print(bytes(b2), b2.log)
b3 = B()
print(bytearray(b3), b3.log)
class Bad:
    def __buffer__(self, flags): return b'abc'
try:
    memoryview(Bad())
except TypeError as e:
    print('bad', e)
class Plain:
    pass
for fn in [lambda: memoryview(Plain()), lambda: bytes(Plain()),
           lambda: bytearray(Plain())]:
    try:
        fn()
    except TypeError as e:
        print('TypeError', e)
""",
    # buffer objects in host consumers (v0.57)
    """
import array, base64, hashlib, io, struct, zlib
class B:
    def __init__(self, data=b'abc'):
        self.data = bytearray(data)
        self.log = []
    def __buffer__(self, flags):
        self.log.append(('buffer', flags))
        return memoryview(self.data)
    def __release_buffer__(self, view):
        self.log.append(('release', type(view).__name__))
b = B()
print(hashlib.md5(b).hexdigest()[:6], b.log)
b = B()
buf = io.BytesIO()
buf.write(b)
print(buf.getvalue(), b.log)
b = B()
print(zlib.decompress(zlib.compress(b)), b.log)
b = B()
print(base64.b64encode(b), b.log)
b = B()
print(b','.join([b]), b.log)
try:
    print(struct.pack('3s', B()))
except Exception as e:
    print('struct', type(e).__name__, e)
try:
    print(array.array('b', B()))
except TypeError as e:
    print('array', e)
class Bad:
    def __buffer__(self, flags): raise ValueError('buffer boom')
try:
    hashlib.md5(Bad())
except ValueError as e:
    print('hashlib bad', e)
try:
    b','.join([Bad()])
except TypeError as e:
    print('join bad', e)
try:
    b','.join([1, b'a'])
except TypeError as e:
    print('join item', e)
print(b','.join([memoryview(b'a'), bytearray(b'b')]))
""",
    # __bytes__ (v0.57)
    """
class C:
    def __bytes__(self): return b'xyz'
print(bytes(C()))
try:
    print(bytearray(C()))
except TypeError as e:
    print('bytearray C', e)
class SubBytes(bytes):
    def __bytes__(self): return b'override'
    def __buffer__(self, flags):
        print('sub buffer', flags)
        return memoryview(b'bufview')
print(bytes(SubBytes(b'abc')),
      memoryview(SubBytes(b'abc')).tobytes())
print(b','.join([SubBytes(b'abc')]))
class MyInt(int):
    def __bytes__(self): return b'myint'
print(bytes(MyInt(3)))
class BadRet:
    def __bytes__(self): return bytearray(b'x')
try:
    print(bytes(BadRet()))
except TypeError as e:
    print('bad return', e)
class SubRet:
    def __bytes__(self): return SubBytes(b'abc')
print(bytes(SubRet()), type(bytes(SubRet())).__name__)
class Both:
    def __bytes__(self): return b'frombytes'
    def __iter__(self): return iter([65])
print(bytes(Both()))
""",
    # memoryview of writable/subclass buffers (v0.57)
    """
import array
mv = memoryview(bytearray(b'xyz'))
mv[0] = 65
print(mv.tobytes(), mv.tolist(), mv.readonly)
print(memoryview(array.array('i', [1, 2])).tolist())
print(memoryview(array.array('i', [1, 2])).format)
class MyBytes(bytes): pass
class MyByteArray(bytearray): pass
class MyArray(array.array): pass
print(memoryview(MyBytes(b'ab')).tobytes())
ba = MyByteArray(b'xy')
mv = memoryview(ba)
mv[0] = 65
print(ba, mv.tobytes())
print(memoryview(MyArray('i', [3, 4])).tolist())
print(memoryview(object=b'ab').tobytes())
for fn in [lambda: memoryview(), lambda: memoryview(b'a', b'b'),
           lambda: memoryview(1), lambda: memoryview('ab')]:
    try:
        fn()
    except TypeError as e:
        print('TypeError', e)
print(type(memoryview).__name__,
      isinstance(memoryview(b'a'), memoryview))
try:
    class MyMV(memoryview):
        pass
except TypeError as e:
    print('MyMV', e)
""",
    # bytes/bytearray arguments (v0.57)
    """
print(bytes(), bytes(3), bytes([65, 66]), bytes('ab', 'utf-8'))
print(bytearray(), bytearray(2), bytearray(b'ab'))
print(bytes(source=b'ab'), bytearray(source=b'ab'))
print(bytes(source='ab', encoding='utf-8'))
class Iter:
    def __iter__(self): return iter([65, 66])
print(bytes(Iter()), bytearray(Iter()))
def gen():
    yield 65
    yield 66
print(bytes(gen()))
for fn in [lambda: bytes(None), lambda: bytearray(None),
           lambda: bytes(3.5), lambda: bytes(-1),
           lambda: bytes([65, 256]), lambda: bytes(['a']),
           lambda: bytes(b'ab', 'utf-8'),
           lambda: bytes('ab', errors='strict'),
           lambda: bytes(errors='strict'),
           lambda: bytes(foo=1),
           lambda: bytes(b'ab', source=b'cd'),
           lambda: bytes(b'ab', encoding=None),
           lambda: bytes('ab', 'utf-8', errors=None),
           lambda: bytes(encoding=None),
           lambda: bytes(1, 2, 3, 4)]:
    try:
        print(fn())
    except Exception as e:
        print(type(e).__name__, e)
""",
    # print writes piece by piece (v0.57)
    """
class W:
    def __init__(self): self.parts = []
    def write(self, s):
        self.parts.append(s)
        return len(s)
    def flush(self): self.parts.append('<flush>')
w = W()
print('a', 'b', sep='-', end='!', file=w, flush=True)
print(w.parts)
w = W()
print(file=w)
print(w.parts)
w = W()
print('x', file=w)
print(w.parts)
print('a', sep=None, end=None)
for fn in [lambda: print('a', sep=1), lambda: print('a', end=1),
           lambda: print('a', file=object())]:
    try:
        fn()
    except Exception as e:
        print(type(e).__name__, e)
class Bad:
    def __str__(self): raise ValueError('str boom')
w = W()
try:
    print('a', Bad(), 'c', file=w)
except ValueError as e:
    print(e, w.parts)
class MyStr(str): pass
w = W()
print('a', 'b', sep=MyStr('-'), end=MyStr('!'), file=w)
print(w.parts)
""",
    # sys.unraisablehook (v0.57)
    """
import gc, sys, weakref
log = []
old = sys.unraisablehook
sys.unraisablehook = lambda a: log.append(
    (a.exc_type.__name__, str(a.exc_value), a.err_msg,
     type(a.object).__name__,
     getattr(a.object, '__qualname__', None),
     a.exc_traceback is not None, len(a), isinstance(a, tuple)))
class C:
    def __del__(self):
        raise ValueError('del boom')
c = C()
del c
gc.collect()
print('del', log)
log.clear()
class MyErr(Exception): pass
class D:
    def __del__(self):
        raise MyErr('custom del')
d = D()
del d
gc.collect()
print('custom del', log)
log.clear()
def gen():
    try:
        yield 1
    finally:
        raise ValueError('gen close')
g = gen()
next(g)
del g
gc.collect()
print('gen', log)
log.clear()
class E: pass
e = E()
r = weakref.ref(e, lambda ref: 1 / 0)
del e
gc.collect()
print('weakref', log)
log.clear()
e2 = E()
weakref.finalize(e2, lambda: 1 / 0)
del e2
gc.collect()
print('finalize', log)
log.clear()
def badcb(phase, info):
    raise MyErr('gc boom')
gc.callbacks.append(badcb)
print('callbacks', badcb in gc.callbacks,
      gc.callbacks[-1] is badcb, list(gc.callbacks)[-1] is badcb)
gc.collect()
print('gc', log)
gc.callbacks.remove(badcb)
print('callbacks after remove', badcb in gc.callbacks)
sys.unraisablehook = old
""",
    # atexit callback exceptions are unraisable (v0.57)
    """
import atexit, sys
log = []
old = sys.unraisablehook
sys.unraisablehook = lambda a: log.append(
    (a.exc_type.__name__, str(a.exc_value), a.err_msg,
     type(a.object).__name__))
class MyErr(Exception): pass
def bye():
    raise MyErr('custom bye')
print(atexit.register(bye) is bye)
atexit._run_exitfuncs()
print(log)
sys.unraisablehook = old
try:
    atexit.register(42)
except TypeError as e:
    print('TypeError', e)
calls = []
def f(x):
    calls.append(x)
atexit.register(f, 1)
atexit.unregister(f)
atexit._run_exitfuncs()
print('calls', calls)
""",
    # sqlite3 adapters and converters (v0.57)
    """
import sqlite3
con = sqlite3.connect(':memory:')
con.execute('create table t (a, b)')
class Point:
    def __init__(self, x, y): self.x, self.y = x, y
sqlite3.register_adapter(Point, lambda p: f'{p.x};{p.y}')
sqlite3.register_converter(
    'point', lambda b: Point(*map(int, b.decode().split(';'))))
con.execute('insert into t values (?, ?)', (Point(3, 4), 1))
print(con.execute('select a, b from t').fetchall())
con2 = sqlite3.connect(':memory:',
                       detect_types=sqlite3.PARSE_DECLTYPES)
con2.execute('create table p (pt point)')
con2.execute('insert into p values (?)', (Point(5, 6),))
pt = con2.execute('select pt from p').fetchone()[0]
print(pt.x, pt.y, type(pt).__name__)
class MyInt(int): pass
class MyStr(str): pass
class MyFloat(float): pass
class MyBytes(bytes): pass
con.execute('insert into t values (?, ?)', (MyInt(5), MyStr('x')))
con.execute('insert into t values (?, ?)',
            (MyFloat(1.5), MyBytes(b'y')))
print(con.execute(
    'select a, typeof(a), b, typeof(b) from t').fetchall()[1:])
con.executemany('insert into t values (?, ?)',
                [(Point(1, 1), 0), (Point(2, 2), 0)])
con.execute('insert into t values (:pt, :n)',
            {'pt': Point(9, 9), 'n': 3})
print(con.execute('select a, b from t').fetchall()[-1])
""",
    # sqlite3 __conform__, adapt, unsupported types (v0.57)
    """
import sqlite3
con = sqlite3.connect(':memory:')
con.execute('create table t (a, b)')
class Conform:
    def __conform__(self, protocol):
        print('conform', protocol is sqlite3.PrepareProtocol)
        return 'conformed'
con.execute('insert into t values (?, ?)', (Conform(), 2))
print(con.execute('select a from t').fetchall()[-1])
class Unsupported: pass
for value in [Unsupported(), lambda: 1, Unsupported]:
    try:
        con.execute('insert into t values (?, ?)', (1, value))
    except Exception as e:
        print(type(e).__name__, e)
class Point:
    def __init__(self, x, y): self.x, self.y = x, y
class SubPoint(Point): pass
sqlite3.register_adapter(Point, lambda p: f'{p.x};{p.y}')
try:
    con.execute('insert into t values (?, ?)', (SubPoint(1, 2), 0))
except Exception as e:
    print('subclass', type(e).__name__, e)
class BadAdapter: pass
sqlite3.register_adapter(BadAdapter, lambda v: 1 / 0)
try:
    con.execute('insert into t values (?, ?)', (BadAdapter(), 0))
except ZeroDivisionError as e:
    print('adapter raises', e)
class MyErr(Exception): pass
class BadAdapter2: pass
def bad_adapter(v):
    raise MyErr('adapter custom')
sqlite3.register_adapter(BadAdapter2, bad_adapter)
try:
    con.execute('insert into t values (?, ?)', (BadAdapter2(), 0))
except MyErr as e:
    print('adapter custom', e)
print(sqlite3.adapt(Point(7, 8), sqlite3.PrepareProtocol))
print(sqlite3.adapt(Conform(), sqlite3.PrepareProtocol))
try:
    sqlite3.adapt(Unsupported(), sqlite3.PrepareProtocol)
except Exception as e:
    print('adapt unsupported', type(e).__name__, e)
print(sqlite3.adapt(Unsupported(), sqlite3.PrepareProtocol, 'alt'))
""",
    # configparser interpolation subclasses (v0.58)
    """
import configparser
class MyInterp(configparser.BasicInterpolation):
    def before_get(self, parser, section, option, value, defaults):
        return value.upper() + '!'
m = MyInterp()
cfg = configparser.ConfigParser(interpolation=m)
cfg.read_string('[s]\\nx = hi %(y)s\\ny = there\\n')
print(cfg.get('s', 'x'), cfg._interpolation is m)
print(isinstance(m, configparser.Interpolation))
class ExtInterp(configparser.ExtendedInterpolation):
    def before_get(self, parser, section, option, value, defaults):
        return '[' + super().before_get(
            parser, section, option, value, defaults) + ']'
    def before_set(self, parser, section, option, value):
        return value + ' [set]'
cfg2 = configparser.ConfigParser(interpolation=ExtInterp())
cfg2.read_string('[s]\\nx = hi ${y}\\ny = there\\n')
print(cfg2.get('s', 'x'))
cfg2.set('s', 'z', 'new')
print(cfg2.get('s', 'z', raw=True))
class PlainInterp(configparser.Interpolation):
    def before_get(self, parser, section, option, value, defaults):
        return value.replace('%', '%%')
cfg3 = configparser.ConfigParser(interpolation=PlainInterp())
cfg3.read_string('[s]\\nx = 100%\\n')
print(cfg3.get('s', 'x'))
try:
    configparser.ConfigParser(interpolation='nope')
except TypeError as e:
    print('err', e)
""",
    # zipfile.ZipInfo subclass (v0.58)
    """
import zipfile, io, copy, pickle
class MyInfo(zipfile.ZipInfo):
    def is_dir(self):
        return self.filename.endswith('/')
info = MyInfo('dir/', date_time=(2020, 1, 2, 3, 4, 5))
info.custom = 'x'
print(info.is_dir(), vars(info), repr(info))
buf = io.BytesIO()
with zipfile.ZipFile(buf, 'w') as z:
    z.writestr(info, '')
    z.writestr(MyInfo('a.txt', date_time=(2020, 1, 2, 3, 4, 5)),
               'hello')
print(info.file_size, info.header_offset)
buf.seek(0)
with zipfile.ZipFile(buf) as z:
    print(z.namelist(), z.read('a.txt'))
    print([type(i).__name__ for i in z.infolist()])
c = copy.copy(info)
c.filename = 'other/'
print(info.filename, c.filename, c.custom, type(c).__name__)
d = copy.deepcopy(info)
print(d.filename, d.custom, d is info)
for proto in (0, 2, 5):
    try:
        p = pickle.loads(pickle.dumps(info, protocol=proto))
        print(proto, type(p).__name__, p.filename, p.custom,
              p.is_dir())
    except TypeError as e:
        print(proto, 'TypeError', e)
class SlotsInfo(zipfile.ZipInfo):
    __slots__ = ()
s = SlotsInfo('b.txt')
try:
    s.custom = 1
except AttributeError as e:
    print('slots', e)
print(hasattr(s, '__dict__'), s.filename)
""",
    # tarfile.TarInfo subclass (v0.58)
    """
import tarfile, io, copy, pickle
class MyInfo(tarfile.TarInfo):
    pass
info = MyInfo('a.txt')
info.size = 5
info.custom = 'y'
buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode='w') as t:
    t.addfile(info, io.BytesIO(b'hello'))
print(info.name, info.size, info.isfile())
buf.seek(0)
with tarfile.open(fileobj=buf, mode='r') as t:
    members = t.getmembers()
    print([(type(m).__name__, m.name, m.size) for m in members])
    print(t.extractfile(members[0]).read())
c = copy.copy(info)
c.name = 'b.txt'
print(info.name, c.name, c.custom, type(c).__name__)
for proto in (0, 2, 5):
    try:
        p = pickle.loads(pickle.dumps(info, protocol=proto))
        print(proto, type(p).__name__, p.name, p.size, p.custom)
    except TypeError as e:
        print(proto, 'TypeError', e)
""",
    # plain host bases handed back to their library (v0.58)
    """
import argparse, logging, io, csv, ast
class MyAction(argparse.Action):
    def __call__(self, parser, namespace, values,
                 option_string=None):
        setattr(namespace, self.dest, values.upper())
p = argparse.ArgumentParser(prog='x')
p.add_argument('--name', action=MyAction, default='none')
print(p.parse_args(['--name', 'bob']), p.parse_args([]))
class MyFormatter(logging.Formatter):
    def format(self, record):
        return 'MY:' + record.getMessage()
class MyHandler(logging.Handler):
    def emit(self, record):
        print('handled:', self.format(record))
handler = MyHandler()
fmt = MyFormatter()
handler.setFormatter(fmt)
print(handler.formatter is fmt)
log = logging.getLogger('pyroboros_probe_v058')
log.handlers = [handler]
log.setLevel(logging.INFO)
log.propagate = False
log.info('hi there')
class Visitor(ast.NodeVisitor):
    def visit_Name(self, node):
        print('name', node.id)
        self.generic_visit(node)
Visitor().visit(ast.parse('x + y'))
class MyDialect(csv.Dialect):
    delimiter = '|'
    quotechar = '"'
    doublequote = True
    skipinitialspace = False
    lineterminator = '\\n'
    quoting = csv.QUOTE_MINIMAL
out = io.StringIO()
csv.writer(out, dialect=MyDialect).writerow(['a', 'b|c'])
print(repr(out.getvalue()))
print(list(csv.reader(io.StringIO('x|y\\n'), dialect=MyDialect())))
""",
    # plain host base __getattr__/property (v0.58)
    """
import configparser
class MyInterp(configparser.BasicInterpolation):
    def __getattr__(self, name):
        return 'ga:' + name
    @property
    def doubled(self):
        return 42
m = MyInterp()
print(m.whatever, m.doubled)
cfg = configparser.ConfigParser(interpolation=m)
cfg.read_string('[s]\\nx = hi\\n')
print(cfg.get('s', 'x'))
""",
    # sys.intern exact-str rule (v0.58)
    """
import sys
class S(str): pass
class C: pass
def f(): pass
for value in [S('a'), C(), C, f, 123, b'a', None, True]:
    try:
        print(sys.intern(value))
    except TypeError as e:
        print('err', e)
print(sys.intern('hello') is sys.intern('hello'))
from sys import intern
try:
    intern(S('x'))
except TypeError as e:
    print('err', e)
try:
    sys.intern()
except TypeError as e:
    print('err', e)
try:
    sys.intern('a', 'b')
except TypeError as e:
    print('err', e)
""",
    # pydoc describe/render_doc for interpreted objects (v0.59)
    """
import pydoc, re
def clean(text):
    return re.sub(r'.\\x08', '', text)
def f(x, y=2):
    \"\"\"Add things.

    More detail here.
    \"\"\"
    return x + y
class C:
    \"\"\"A class doc.\"\"\"
    x = 5
    def m(self, a):
        \"\"\"Method doc.\"\"\"
        return a
    @classmethod
    def cm(cls):
        \"\"\"CM doc.\"\"\"
    @staticmethod
    def s(a):
        \"\"\"S doc.\"\"\"
    @property
    def p(self):
        \"\"\"Prop doc.\"\"\"
        return 1
for obj in [f, C, C(), C.m, C().m, C.cm, int, len, 42, "text"]:
    print(pydoc.describe(obj))
print(clean(pydoc.render_doc(f)))
print(clean(pydoc.render_doc(C)))
print(clean(pydoc.render_doc(C())))
print(clean(pydoc.render_doc(C().m)))
print(clean(pydoc.render_doc('__main__.f')))
try:
    pydoc.render_doc('no_such_thing_xyz')
except ImportError as e:
    print('ImportError', str(e).splitlines()[0])
""",
    # pydoc subclass/dataclass/enum/ABC/host-base docs (v0.59)
    """
import pydoc, re, dataclasses, enum, abc
def clean(text):
    return re.sub(r'.\\x08', '', text)
class Base:
    \"\"\"Base doc.\"\"\"
    def m(self):
        \"\"\"M doc.\"\"\"
class Child(Base):
    \"\"\"Child doc.\"\"\"
    def extra(self):
        \"\"\"Extra doc.\"\"\"
print(clean(pydoc.render_doc(Child)))
@dataclasses.dataclass
class D:
    x: int
    y: str = 'a'
print(D.__doc__)
print(clean(pydoc.render_doc(D)))
class Color(enum.Enum):
    RED = 1
    GREEN = 2
text = clean(pydoc.render_doc(Color))
print('RED = <Color.RED: 1>' in text, 'Methods inherited' in text)
class Shape(abc.ABC):
    @abc.abstractmethod
    def area(self):
        \"\"\"Area doc.\"\"\"
text = clean(pydoc.render_doc(Shape))
print('__abstractmethods__' in text, 'area(self)' in text)
class MyList(list):
    \"\"\"ML doc.\"\"\"
    def extra(self):
        \"\"\"E doc.\"\"\"
text = clean(pydoc.render_doc(MyList))
print('Methods inherited from builtins.list' in text,
      'append(self, object, /)' in text, 'extra(self)' in text)
""",
    # pydoc doc/Helper, builtin help, module docs (v0.59)
    """
import pydoc, io, contextlib, re, sys
def clean(text):
    return re.sub(r'.\\x08', '', text)
def f(x):
    \"\"\"F doc.\"\"\"
    return x
class C:
    \"\"\"C doc.\"\"\"
    def m(self):
        \"\"\"M doc.\"\"\"
out = io.StringIO()
pydoc.doc(f, output=out)
print(clean(out.getvalue()))
out = io.StringIO()
pydoc.Helper(output=out).help(f)
print(clean(out.getvalue()))
sys.stdin = io.StringIO()
out = io.StringIO()
with contextlib.redirect_stdout(out):
    help(f)
print(clean(out.getvalue()))
out = io.StringIO()
with contextlib.redirect_stdout(out):
    help(int)
text = clean(out.getvalue())
print(text.splitlines()[0], 'class int(object)' in text)
print(type(help).__name__, repr(help))
text = clean(pydoc.render_doc(sys.modules['__main__']))
print('function f' in text, 'class C' in text, 'M doc.' in text)
print(clean(pydoc.render_doc('math.sqrt')).splitlines()[0])
""",
    # pydoc getdoc comments, allmethods, HTML, writedoc (v0.59)
    """
import pydoc, inspect, os, tempfile
# comment for f
# second line
def f():
    pass
class C:
    # comment for m
    def m(self):
        pass
    __slots__ = {'x': 'x doc'}
print(repr(pydoc.getdoc(f)), repr(inspect.getcomments(f)))
print(repr(pydoc.getdoc(C.m)))
print(repr(pydoc.getdoc(C.x)), pydoc.describe(C.x))
print(sorted(pydoc.allmethods(C))[:3], 'm' in pydoc.allmethods(C))
print(pydoc.classname(C, '__main__'), pydoc.parentname(C.m, '__main__'))
print(pydoc.isdata(5), pydoc.isdata(f), pydoc.visiblename('x'),
      pydoc.visiblename('_x'), pydoc.splitdoc('One.\\n\\nTwo.'))
html = pydoc.HTMLDoc().docclass(C, 'C', '__main__')
print('C' in html, 'm' in html)
html = pydoc.HTMLDoc().docroutine(f, 'f', '__main__')
print('f' in html, 'comment for f' in html)
cwd = os.getcwd()
with tempfile.TemporaryDirectory() as tmp:
    os.chdir(tmp)
    try:
        pydoc.writedoc('math')
        print(os.path.exists('math.html'),
              'sqrt' in open('math.html').read())
    finally:
        os.chdir(cwd)
""",
    # dis instructions/Bytecode/code_info and errors (v0.59)
    """
import dis, io
def f(x, y=2):
    z = x + y
    return z * 3
names = [i.opname for i in dis.get_instructions(f)]
print('LOAD_FAST' in names, 'BINARY_OP' in names,
      'RETURN_VALUE' in names, 'STORE_FAST' in names)
args = [(i.opname, i.argrepr) for i in dis.get_instructions(f)
        if i.opname in ('LOAD_FAST', 'STORE_FAST')]
print(args[:3])
lines = [i.starts_line for i in dis.get_instructions(f)
         if i.starts_line is not None]
print(lines[-2:] == [3, 4] or lines == [3, 4], lines[-1])
bc = dis.Bytecode(f)
print(bc.codeobj is f.__code__, bc.first_line == f.__code__.co_firstlineno)
print('LOAD_FAST' in bc.dis(), 'Name:' in bc.info(),
      'Argument count:    2' in bc.info())
print(repr(bc).startswith('Bytecode(<function f'))
info = dis.code_info(f)
print('Name:              f' in info, 'x' in info, '3' in info)
out = io.StringIO()
dis.show_code(f, file=out)
print('Name:' in out.getvalue())
for obj in [len, 42]:
    try:
        dis.dis(obj)
    except TypeError as e:
        print('TypeError', e)
try:
    list(dis.get_instructions(len))
except TypeError as e:
    print('TypeError', e)
class C:
    def m(self):
        return 1
out = io.StringIO()
dis.dis(C, file=out)
print('Disassembly of m:' in out.getvalue())
out = io.StringIO()
dis.dis("x = 1\\ny = x + 1", file=out)
print('STORE_NAME' in out.getvalue())
""",
    # dis nested/module/generator, opcode tables (v0.59)
    """
import dis, io, sys
def outer(x):
    def inner(y):
        return y + 1
    return inner(x)
out = io.StringIO()
dis.dis(outer, file=out)
text = out.getvalue()
print('Disassembly of <code object inner' in text)
out = io.StringIO()
dis.dis(outer, file=out, depth=0)
print('Disassembly of <code object inner' in out.getvalue())
def gen():
    yield 1
out = io.StringIO()
dis.dis(gen(), file=out)
print('YIELD' in out.getvalue())
code = compile("x = 1", "<s>", "exec")
out = io.StringIO()
dis.dis(code, file=out)
print('STORE_NAME' in out.getvalue())
print(dis.opname[dis.opmap['LOAD_FAST']])
print(dis.stack_effect(dis.opmap['LOAD_FAST'], 0))
for args in [(999999, 0), (dis.opmap['LOAD_FAST'], None)]:
    try:
        print(dis.stack_effect(*args))
    except ValueError as e:
        print('ValueError', e)
print(dis.pretty_flags(outer.__code__.co_flags))
starts = list(dis.findlinestarts(outer.__code__))
print(starts[0][1] >= outer.__code__.co_firstlineno, len(starts) >= 2)
labels = dis.findlabels(outer.__code__.co_code)
print(isinstance(labels, list))
out = io.StringIO()
dis.dis(sys.modules['__main__'], file=out)
print('Disassembly of outer:' in out.getvalue())
""",
    # monitoring tool lifecycle, validation, register_callback (v0.60)
    """
import sys
m = sys.monitoring
E = m.events
print(m.DEBUGGER_ID, m.COVERAGE_ID, m.PROFILER_ID, m.OPTIMIZER_ID)
print(E.PY_START, E.CALL, E.LINE, E.C_RAISE, E.NO_EVENTS)
print(m.DISABLE is m.MISSING)
def t(fn):
    try:
        print(repr(fn()))
    except BaseException as e:
        print(type(e).__name__, str(e))
t(lambda: m.use_tool_id(6, 'x'))
t(lambda: m.use_tool_id(3, 123))
t(lambda: m.set_events(3, E.PY_START))
print(m.get_events(3), m.get_tool(3), m.free_tool_id(3))
m.use_tool_id(3, 'tool')
t(lambda: m.use_tool_id(3, 'again'))
t(lambda: m.set_events(3, E.C_RETURN))
t(lambda: m.set_events(3, 1 << 30))
t(lambda: m.register_callback(3, E.PY_START | E.PY_RETURN, None))
def cb(code, offset):
    pass
print(m.register_callback(3, E.PY_START, cb))
print(m.register_callback(3, E.PY_START, None) is cb)
print(m.register_callback(3, E.PY_START, None))
m.set_events(3, E.PY_START)
print(m.get_events(3), m._all_events())
m.free_tool_id(3)
print(m.get_tool(3), m.get_events(3))
m.use_tool_id(3, 'again')
m.set_events(3, 0)
m.free_tool_id(3)
from sys import monitoring
print(monitoring is m)
""",
    # monitoring PY_START/LINE/CALL/C_RETURN/PY_RETURN sequence (v0.60)
    """
import sys
m = sys.monitoring
E = m.events
log = []
def g(x):
    return x + 1
def f():
    a = g(1)
    b = len([1, 2])
    return a + b
m.use_tool_id(3, 't')
for name in ['PY_START', 'PY_RETURN', 'LINE', 'CALL', 'C_RETURN', 'C_RAISE']:
    def cb(code, offset, *rest, name=name):
        if code.co_name in ('f', 'g'):
            log.append((name, code.co_name,
                        [getattr(r, '__name__', type(r).__name__)
                         for r in rest]))
    m.register_callback(3, getattr(E, name), cb)
m.set_events(3, E.PY_START | E.PY_RETURN | E.LINE | E.CALL
             | E.C_RETURN | E.C_RAISE)
print(f())
m.set_events(3, 0)
m.free_tool_id(3)
for entry in log:
    print(entry)
""",
    # monitoring generator yield/resume/throw, yield-from (v0.60)
    """
import sys
m = sys.monitoring
E = m.events
log = []
def gen():
    yield 1
    try:
        yield 2
    except KeyError:
        yield 3
    return 9
def sub():
    yield 10
    return 5
def outer():
    r = yield from sub()
    yield r
m.use_tool_id(3, 't')
for name in ['PY_START', 'PY_RESUME', 'PY_YIELD', 'PY_RETURN',
             'PY_THROW', 'PY_UNWIND', 'RAISE',
             'EXCEPTION_HANDLED', 'STOP_ITERATION']:
    def cb(code, offset, *rest, name=name):
        if code.co_name in ('gen', 'sub', 'outer'):
            log.append((name, code.co_name,
                        [type(r).__name__ for r in rest]))
    m.register_callback(3, getattr(E, name), cb)
m.set_events(3, E.PY_START | E.PY_RESUME | E.PY_YIELD
             | E.PY_RETURN | E.PY_THROW | E.PY_UNWIND | E.RAISE
             | E.EXCEPTION_HANDLED | E.STOP_ITERATION)
it = gen()
print(next(it), next(it), it.throw(KeyError))
try:
    next(it)
except StopIteration as e:
    print('stop', e.value)
print(list(outer()))
m.set_events(3, 0)
m.free_tool_id(3)
for entry in log:
    print(entry)
""",
    # monitoring raise/handled/unwind/reraise (v0.60)
    """
import sys
m = sys.monitoring
E = m.events
log = []
def boom():
    raise ValueError('x')
def catcher():
    try:
        boom()
    except ValueError:
        return 'caught'
def reraise_fn():
    try:
        raise KeyError()
    except KeyError:
        raise
m.use_tool_id(3, 't')
for name in ['PY_START', 'PY_RETURN', 'PY_UNWIND', 'RAISE',
             'EXCEPTION_HANDLED', 'RERAISE']:
    def cb(code, offset, *rest, name=name):
        if code.co_name in ('boom', 'catcher', 'reraise_fn'):
            log.append((name, code.co_name,
                        [type(r).__name__ for r in rest]))
    m.register_callback(3, getattr(E, name), cb)
m.set_events(3, E.PY_START | E.PY_RETURN | E.PY_UNWIND
             | E.RAISE | E.EXCEPTION_HANDLED | E.RERAISE)
print(catcher())
try:
    reraise_fn()
except KeyError:
    print('reraised')
m.set_events(3, 0)
m.free_tool_id(3)
for entry in log:
    print(entry)
""",
    # monitoring local events, multiple tools, DISABLE, callback exception (v0.60)
    """
import sys
m = sys.monitoring
E = m.events
log = []
def f():
    return len([1])
def g():
    return 2
m.use_tool_id(3, 't3')
m.use_tool_id(4, 't4')
m.register_callback(3, E.PY_START,
    lambda c, o: log.append(('t3', c.co_name))
    if c.co_name in ('f', 'g') else None)
m.register_callback(3, E.CALL,
    lambda c, o, fn, a: log.append(('t3call', c.co_name))
    if c.co_name in ('f', 'g') else None)
m.register_callback(3, E.C_RETURN,
    lambda c, o, fn, a: log.append(('t3cret', c.co_name))
    if c.co_name in ('f', 'g') else None)
m.register_callback(4, E.PY_START,
    lambda c, o: log.append(('t4', c.co_name))
    if c.co_name in ('f', 'g') else None)
m.set_events(4, E.PY_START)
m.set_local_events(3, f.__code__, E.PY_START | E.CALL)
print(f(), g(), m.get_local_events(3, f.__code__),
      m.get_local_events(3, g.__code__))
m.set_local_events(3, f.__code__, 0)
m.set_events(4, 0)
m.free_tool_id(4)
print(log)
log.clear()
cnt = [0]
def dis(code, offset):
    if code.co_name in ('f', 'g'):
        cnt[0] += 1
        return m.DISABLE
m.register_callback(3, E.PY_START, dis)
m.set_events(3, E.PY_START)
f(); f(); g(); g()
print('disabled count', cnt[0])
m.set_events(3, 0)
m.set_events(3, E.PY_START)
f()
print('after reset', cnt[0])
m.restart_events()
f(); g()
print('after restart', cnt[0])
def bad(code, offset):
    if code.co_name == 'f':
        raise RuntimeError('cb boom')
m.register_callback(3, E.PY_START, bad)
try:
    f()
except RuntimeError as e:
    print('callback exc', e, m.get_events(3))
m.set_events(3, 0)
m.free_tool_id(3)
""",
    # monitoring CALL classification, MISSING, C_RAISE (v0.60)
    """
import sys, functools
m = sys.monitoring
E = m.events
log = []
class C:
    def __init__(self):
        pass
    def meth(self):
        return 1
    def __call__(self):
        return 2
def inner():
    return 3
def caller():
    c = C()
    a = c.meth()
    b = c()
    d = functools.partial(inner)()
    try:
        len(1)
    except TypeError:
        pass
    return a + b + d
m.use_tool_id(3, 't')
for name in ['CALL', 'C_RETURN', 'C_RAISE', 'PY_START']:
    def cb(code, offset, *rest, name=name):
        if code.co_name == 'caller':
            log.append((name,
                        getattr(rest[0], '__name__',
                                type(rest[0]).__name__),
                        rest[1] is m.MISSING))
    m.register_callback(3, getattr(E, name), cb)
m.set_events(3, E.CALL | E.C_RETURN | E.C_RAISE)
print(caller())
m.set_events(3, 0)
m.free_tool_id(3)
for entry in log:
    print(entry)
""",
    # monitoring coroutine/async-generator events (v0.60)
    """
import sys, asyncio
m = sys.monitoring
E = m.events
log = []
async def other():
    return 7
async def coro():
    r = await other()
    return r + 1
async def agen():
    yield 1
    yield 2
m.use_tool_id(3, 't')
for name in ['PY_START', 'PY_RESUME', 'PY_YIELD', 'PY_RETURN',
             'STOP_ITERATION']:
    def cb(code, offset, *rest, name=name):
        if code.co_name in ('coro', 'other', 'agen'):
            log.append((name, code.co_name))
    m.register_callback(3, getattr(E, name), cb)
m.set_events(3, E.PY_START | E.PY_RESUME | E.PY_YIELD
             | E.PY_RETURN | E.STOP_ITERATION)
co = coro()
try:
    co.send(None)
except StopIteration as e:
    print('coro', e.value)
async def drain():
    out = []
    async for x in agen():
        out.append(x)
    return out
print(asyncio.run(drain()))
m.set_events(3, 0)
m.free_tool_id(3)
for entry in log:
    print(entry)
""",
    # monitoring INSTRUCTION/JUMP/BRANCH local events (v0.60)
    """
import sys
m = sys.monitoring
E = m.events
seen = []
def loop_fn(x):
    s = 0
    for i in range(3):
        if i == x:
            continue
        s += i
    while s < 10:
        s += 1
        break
    return s
m.use_tool_id(3, 't')
for name in ['INSTRUCTION', 'JUMP', 'BRANCH']:
    def cb(code, offset, *rest, name=name):
        if code.co_name == 'loop_fn':
            seen.append((name, type(offset).__name__,
                         tuple(type(r).__name__ for r in rest)))
    m.register_callback(3, getattr(E, name), cb)
m.set_local_events(3, loop_fn.__code__,
                   E.INSTRUCTION | E.JUMP | E.BRANCH)
print(loop_fn(1))
m.set_local_events(3, loop_fn.__code__, 0)
m.free_tool_id(3)
print(sorted(set(seen)))
print(len(seen) > 5)
""",
]



class DifferentialTests(unittest.TestCase):
    def test_snippets_match_cpython(self):
        for index, source in enumerate(SNIPPETS):
            with self.subTest(snippet=index):
                self.assertEqual(run_pyroboros(source), run_cpython(source),
                                 "snippet %d:\n%s" % (index, source))


class ErrorTests(unittest.TestCase):
    def test_name_error(self):
        # Runtime errors are real catchable exceptions now (v0.5).
        with self.assertRaises(pyroboros._Raise) as caught:
            pyroboros.run_source("print(undefined_name)")
        self.assertIsInstance(caught.exception.value, NameError)

    def test_syntax_error(self):
        with self.assertRaises(pyroboros.PyroborosError):
            pyroboros.run_source("def broken(:\n    pass")

    def test_uncaught_exception(self):
        with self.assertRaises(pyroboros._Raise):
            pyroboros.run_source("raise ValueError('boom')")

    def test_starred_target_syntax_errors(self):
        for source in ("for *a in [(1,)]:\n    pass",
                       "a, *b, *c = (1, 2, 3)",
                       "print([x for *x in [(1,)]])"):
            with self.subTest(source=source):
                with self.assertRaises(pyroboros.PyroborosError):
                    pyroboros.run_source(source)

    def test_invalid_decimal_literal(self):
        for source in ("print(1abc)", "print(1.real)"):
            with self.subTest(source=source):
                with self.assertRaises(pyroboros.PyroborosError):
                    pyroboros.run_source(source)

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
        with self.assertRaises(pyroboros._Raise) as caught:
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

    def test_pep479_traceback_through_generator(self):
        # The RuntimeError a StopIteration escaping a generator
        # becomes (PEP 479) keeps the generator's frames.
        source = ("def gen():\n"
                  "    yield 1\n"
                  "    raise StopIteration(42)\n"
                  "for value in gen():\n"
                  "    print(value)\n")
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            with self.assertRaises(pyroboros._Raise) as caught:
                pyroboros.run_source(source, "prog.py")
        self.assertEqual(buffer.getvalue(), "1\n")
        text = pyroboros.format_error(caught.exception,
                                      pyroboros.Interpreter())
        self.assertIn('File "prog.py", line 3, in gen', text)
        self.assertTrue(text.endswith(
            "RuntimeError: generator raised StopIteration"))
        cause = caught.exception.value.__cause__
        self.assertIsInstance(cause, StopIteration)
        self.assertEqual(cause.value, 42)

    def test_traceback_shows_chain(self):
        source = ("try:\n"
                  "    raise ValueError('inner')\n"
                  "except ValueError:\n"
                  "    raise KeyError('outer')\n")
        with self.assertRaises(pyroboros._Raise) as caught:
            pyroboros.run_source(source, "prog.py")
        text = pyroboros.format_error(caught.exception,
                                      pyroboros.Interpreter())
        self.assertIn("ValueError: inner", text)
        self.assertIn("During handling of the above exception, "
                      "another exception occurred:", text)
        self.assertTrue(text.endswith("KeyError: 'outer'"))
        source = ("try:\n"
                  "    raise ValueError('inner')\n"
                  "except ValueError as ve:\n"
                  "    raise KeyError('outer') from ve\n")
        with self.assertRaises(pyroboros._Raise) as caught:
            pyroboros.run_source(source, "prog.py")
        text = pyroboros.format_error(caught.exception,
                                      pyroboros.Interpreter())
        self.assertIn("The above exception was the direct cause "
                      "of the following exception:", text)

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

    def test_traceback_shows_exception_group(self):
        source = ("raise ExceptionGroup('g', [ValueError('a'), "
                  "ExceptionGroup('sub', [TypeError('b')])])\n")
        with self.assertRaises(pyroboros._Raise) as caught:
            pyroboros.run_source(source, "prog.py")
        text = pyroboros.format_error(caught.exception,
                                      pyroboros.Interpreter())
        self.assertIn("ExceptionGroup: g (2 sub-exceptions)", text)
        self.assertIn("ValueError: a", text)
        self.assertIn("ExceptionGroup: sub (1 sub-exception)", text)
        self.assertIn("TypeError: b", text)

    def test_except_star_syntax_errors(self):
        for source in (
                "try:\n    pass\nexcept*:\n    pass\n",
                "try:\n    pass\nexcept ValueError:\n    pass\n"
                "except* TypeError:\n    pass\n",
                "def f():\n    try:\n        pass\n"
                "    except* ValueError:\n        return 1\n",
                "while True:\n    try:\n        pass\n"
                "    except* ValueError:\n        break\n"):
            with self.assertRaises(pyroboros.PyroborosError):
                pyroboros.run_source(source)

    def test_type_parameter_syntax_errors(self):
        for source in (
                "def q[T, T](x): pass\n",
                "type X[T, T] = int\n",
                "class K[T, T]: pass\n",
                "def q[*Ts: int](x): pass\n",
                "def q[**P: int](x): pass\n"):
            with self.assertRaises(pyroboros.PyroborosError):
                pyroboros.run_source(source)

    def test_no_cheating(self):
        # The interpreter itself must not lean on CPython's parser/evaluator.
        path = os.path.join(os.path.dirname(__file__), "..", "pyroboros.py")
        with open(path, encoding="utf-8") as handle:
            source = handle.read()
        for forbidden in ("import ast", "import tokenize", "eval(",
                          "exec(", "compile("):
            self.assertNotIn(forbidden, source)


class BytecodeTests(unittest.TestCase):
    def test_simple_and_nested_def_use_bytecode(self):
        env = pyroboros.run_source(
            "def fast(n):\n"
            "    total = 0\n"
            "    for i in range(n):\n"
            "        total += i\n"
            "    return total\n"
            "def slow(n):\n"
            "    def inner():\n"
            "        return n + 1\n"
            "    return inner()\n"
            "print(fast(5), slow(1))\n")
        self.assertIsNotNone(env.vars["fast"]._code)
        self.assertIsNotNone(env.vars["slow"]._code)
        self.assertEqual(env.vars["slow"]._code.cell_names, ("n",))

    def test_try_with_del_use_bytecode(self):
        env = pyroboros.run_source(
            "import contextlib\n"
            "def run(n):\n"
            "    xs = [1, 2]\n"
            "    try:\n"
            "        with contextlib.nullcontext(n) as value:\n"
            "            result = xs[value]\n"
            "    except IndexError:\n"
            "        result = -1\n"
            "    finally:\n"
            "        del xs\n"
            "    return result\n"
            "print(run(1), run(5))\n")
        self.assertIsNotNone(env.vars["run"]._code)

    def test_except_star_uses_bytecode(self):
        env = pyroboros.run_source(
            "def run(n):\n"
            "    try:\n"
            "        raise ExceptionGroup('g', [ValueError(n),\n"
            "                                   TypeError(n)])\n"
            "    except* ValueError as e:\n"
            "        result = e.exceptions\n"
            "    except* TypeError:\n"
            "        pass\n"
            "    return result\n"
            "def gen():\n"
            "    try:\n"
            "        raise ExceptionGroup('g', [ValueError(1)])\n"
            "    except* ValueError:\n"
            "        yield 'in handler'\n"
            "import asyncio\n"
            "async def amain():\n"
            "    try:\n"
            "        raise ExceptionGroup('g', [ValueError(1)])\n"
            "    except* ValueError:\n"
            "        await asyncio.sleep(0)\n"
            "    return 'done'\n"
            "print(run(1), list(gen()), asyncio.run(amain()))\n")
        for name in ("run", "gen", "amain"):
            self.assertIsNotNone(env.vars[name]._code)
            self.assertIsNot(env.vars[name]._code,
                             pyroboros._CODE_UNSET)

    def test_imports_and_global_nonlocal_use_bytecode(self):
        env = pyroboros.run_source(
            "counter = 0\n"
            "def bump():\n"
            "    global counter\n"
            "    import math\n"
            "    from math import floor\n"
            "    counter += floor(1.9)\n"
            "    return math.ceil(0.1), counter\n"
            "def outer():\n"
            "    count = 0\n"
            "    def inc():\n"
            "        nonlocal count\n"
            "        count += 1\n"
            "        return count\n"
            "    return inc\n"
            "inc = outer()\n"
            "print(bump(), inc(), inc())\n")
        self.assertIsNotNone(env.vars["bump"]._code)
        self.assertIsNotNone(env.vars["inc"]._code)

    def test_unpacking_and_subscript_augassign_use_bytecode(self):
        env = pyroboros.run_source(
            "def add(a, b, c=0):\n"
            "    return a + b + c\n"
            "def run():\n"
            "    xs = [1, 2]\n"
            "    xs[0] += add(*xs, **{'c': 10})\n"
            "    return [0, *xs], {'a': 1, **{'b': 2}}\n"
            "print(run())\n")
        self.assertIsNotNone(env.vars["run"]._code)

    def test_comprehensions_and_genexp_use_bytecode(self):
        env = pyroboros.run_source(
            "def f(xs):\n"
            "    return ([x * 2 for x in xs if x > 1],\n"
            "            {x: x * x for x in xs},\n"
            "            sorted({x % 2 for x in xs}))\n"
            "def g(xs):\n"
            "    return list(x for x in xs)\n"
            "def h(xs):\n"
            "    return [lambda: x for x in xs]\n"
            "def k():\n"
            "    base = 1\n"
            "    gen = (base + i for i in range(2))\n"
            "    base = 10\n"
            "    return list(gen)\n"
            "print(f([1, 2, 3]), g([4]), [fn() for fn in h([9])],\n"
            "      k())\n")
        self.assertIsNotNone(env.vars["f"]._code)
        # A genexp compiles too; xs is read only by the eager
        # outermost iterable, so it stays a plain slot.
        self.assertIsNotNone(env.vars["g"]._code)
        self.assertEqual(env.vars["g"]._code.cell_names, ())
        # A local the genexp element reads late is a cell.
        self.assertIsNotNone(env.vars["k"]._code)
        self.assertEqual(env.vars["k"]._code.cell_names, ("base",))
        # A lambda capturing the comprehension target compiles
        # too, and the target is not a cell of h itself.
        self.assertIsNotNone(env.vars["h"]._code)
        self.assertEqual(env.vars["h"]._code.cell_names, ())

    def test_generator_functions_use_bytecode(self):
        env = pyroboros.run_source(
            "def gen(n):\n"
            "    total = 0\n"
            "    for i in range(n):\n"
            "        total += i\n"
            "        sent = yield total\n"
            "        total += sent or 0\n"
            "    return total\n"
            "def delegating():\n"
            "    result = yield from gen(3)\n"
            "    yield result\n"
            "async def agen():\n"
            "    yield 1\n"
            "g = gen(3)\n"
            "print(next(g), g.send(10), list(g))\n"
            "print(list(delegating()))\n")
        self.assertIsNotNone(env.vars["gen"]._code)
        self.assertIsNotNone(env.vars["delegating"]._code)
        # The code slot is only filled when the function is
        # called, async generators included (see below).
        self.assertIs(env.vars["agen"]._code, pyroboros._CODE_UNSET)

    def test_async_uses_bytecode(self):
        env = pyroboros.run_source(
            "import asyncio\n"
            "async def add(a, b):\n"
            "    await asyncio.sleep(0)\n"
            "    return a + b\n"
            "async def agen(n):\n"
            "    for i in range(n):\n"
            "        await asyncio.sleep(0)\n"
            "        yield i\n"
            "async def main():\n"
            "    total = await add(2, 3)\n"
            "    async for value in agen(3):\n"
            "        total += value\n"
            "    return total\n"
            "print(asyncio.run(main()))\n")
        self.assertIsNotNone(env.vars["add"]._code)
        self.assertIsNotNone(env.vars["agen"]._code)
        self.assertIsNotNone(env.vars["main"]._code)

    def test_nested_class_uses_bytecode(self):
        env = pyroboros.run_source(
            "def make(start):\n"
            "    count = start\n"
            "    class Counter:\n"
            "        def inc(self):\n"
            "            nonlocal count\n"
            "            count += 1\n"
            "            return count\n"
            "    return Counter\n"
            "def plain():\n"
            "    class C:\n"
            "        x = 1\n"
            "    return C.x\n"
            "print(make(1)().inc(), plain())\n")
        self.assertIsNotNone(env.vars["make"]._code)
        self.assertEqual(env.vars["make"]._code.cell_names,
                         ("count",))
        self.assertIsNotNone(env.vars["plain"]._code)

    def test_generic_function_uses_bytecode(self):
        env = pyroboros.run_source(
            "def f[T](x: T) -> T:\n"
            "    total = 0\n"
            "    for i in range(x):\n"
            "        total += i\n"
            "    return total, T\n"
            "def outer():\n"
            "    def inner[T](x: T) -> T:\n"
            "        return x + 1\n"
            "    return inner(1), inner.__type_params__\n"
            "print(f(4), outer())\n")
        self.assertIsNotNone(env.vars["f"]._code)
        self.assertIsNotNone(env.vars["outer"]._code)

    def test_traceback_line_through_bytecode(self):
        source = ("def inner(n):\n"
                  "    total = n + 1\n"
                  "    raise ValueError('deep')\n"
                  "def outer():\n"
                  "    return inner(1) + 1\n"
                  "outer()\n")
        with self.assertRaises(pyroboros._Raise) as caught:
            pyroboros.run_source(source, "prog.py")
        text = pyroboros.format_error(caught.exception,
                                      pyroboros.Interpreter())
        self.assertIn('File "prog.py", line 5, in outer', text)
        self.assertIn('File "prog.py", line 3, in inner', text)
        self.assertTrue(text.endswith("ValueError: deep"))

    def test_traceback_line_through_genexp(self):
        source = ("def f():\n"
                  "    gen = (1 // i for i in [1, 0])\n"
                  "    return list(gen)\n"
                  "f()\n")
        with self.assertRaises(pyroboros._Raise) as caught:
            pyroboros.run_source(source, "prog.py")
        text = pyroboros.format_error(caught.exception,
                                      pyroboros.Interpreter())
        self.assertIn('File "prog.py", line 2, in <genexpr>', text)
        self.assertIn('File "prog.py", line 3, in f', text)
        self.assertTrue(
            text.endswith("ZeroDivisionError: integer division "
                          "or modulo by zero"))


class ShutdownFinalizationTests(unittest.TestCase):
    def test_cli_shutdown_finalizes_like_cpython(self):
        # End of program: atexit handlers, then finalizers of
        # objects still alive (a never-awaited coroutine
        # warns at sys:1, a started generator closes, __del__
        # runs), in CPython's order.
        import re
        import subprocess
        import tempfile
        source = (
            "import atexit\n"
            "atexit.register(lambda: print('atexit'))\n"
            "def gen():\n"
            "    try:\n"
            "        yield 1\n"
            "    finally:\n"
            "        print('gen finally')\n"
            "g = gen(); next(g)\n"
            "async def foo():\n"
            "    return 1\n"
            "c = foo()\n"
            "class C:\n"
            "    def __del__(self):\n"
            "        print('C del')\n"
            "obj = C()\n"
            "print('main done')\n")
        root = os.path.join(os.path.dirname(__file__), "..")
        with tempfile.TemporaryDirectory() as tmp:
            prog = os.path.join(tmp, "prog.py")
            with open(prog, "w", encoding="utf-8") as handle:
                handle.write(source)
            results = []
            for argv in ([sys.executable, prog],
                         [sys.executable,
                          os.path.join(root, "pyroboros.py"), prog]):
                result = subprocess.run(
                    argv, capture_output=True, text=True,
                    timeout=60)
                results.append((
                    result.returncode,
                    re.sub(r"0x[0-9a-f]+", "0xADDR",
                           result.stdout),
                    re.sub(r"0x[0-9a-f]+", "0xADDR",
                           result.stderr)))
        self.assertEqual(results[0], results[1])


class UnraisableTests(unittest.TestCase):
    def test_cli_unraisable_matches_cpython(self):
        # The default sys.unraisablehook format for a
        # __del__ and an atexit callback, a hook that itself
        # raises, and a non-callable hook (v0.57).
        import re
        import subprocess
        import tempfile
        source = (
            "import atexit, gc, sys\n"
            "class C:\n"
            "    def __del__(self):\n"
            "        raise ValueError('del boom')\n"
            "c = C()\n"
            "del c\n"
            "gc.collect()\n"
            "def bad_hook(args):\n"
            "    raise KeyError('hook boom')\n"
            "sys.unraisablehook = bad_hook\n"
            "c = C()\n"
            "del c\n"
            "gc.collect()\n"
            "sys.unraisablehook = 42\n"
            "c = C()\n"
            "del c\n"
            "gc.collect()\n"
            "sys.unraisablehook = sys.__unraisablehook__\n"
            "def bye():\n"
            "    raise ValueError('bye boom')\n"
            "atexit.register(bye)\n"
            "print('main done')\n")
        root = os.path.join(os.path.dirname(__file__), "..")
        with tempfile.TemporaryDirectory() as tmp:
            prog = os.path.join(tmp, "prog.py")
            with open(prog, "w", encoding="utf-8") as handle:
                handle.write(source)
            results = []
            for argv in ([sys.executable, prog],
                         [sys.executable,
                          os.path.join(root, "pyroboros.py"), prog]):
                result = subprocess.run(
                    argv, capture_output=True, text=True,
                    timeout=60)
                results.append((
                    result.returncode,
                    re.sub(r"0x[0-9a-f]+", "0xADDR",
                           result.stdout),
                    re.sub(r"0x[0-9a-f]+", "0xADDR",
                           result.stderr)))
        self.assertEqual(results[0], results[1])


class SyntaxWarningTests(unittest.TestCase):
    def test_module_level_warnings_match_cpython(self):
        # A whole program: escape warnings first (source
        # order), then "is"/assert warnings, with the
        # program's filename and lines, like CPython.
        import warnings
        source = ("y = 2\n"
                  "z = y is 1\n"
                  "x = '\\d'\n"
                  "assert (1, 2)\n")
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            compile(source, "prog.py", "exec")
            expected = [(w.category.__name__, str(w.message),
                         w.filename, w.lineno) for w in caught]
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            with redirect_stdout(io.StringIO()):
                pyroboros.run_source(source, "prog.py")
            actual = [(w.category.__name__, str(w.message),
                       w.filename, w.lineno) for w in caught]
        self.assertEqual(actual, expected)

    def test_cli_warning_filters(self):
        # The host -W flag governs SyntaxWarnings, like
        # CPython: always shows them, ignore hides them,
        # error makes them a SyntaxError.
        import subprocess
        root = os.path.join(os.path.dirname(__file__), "..")
        code = "x = '\\d'\nprint(x)"
        for flag, shown, returncode in (
                ("always", True, 0), ("ignore", False, 0),
                ("error", True, 1)):
            with self.subTest(flag=flag):
                result = subprocess.run(
                    [sys.executable, "-W", flag, "pyroboros.py",
                     "-c", code],
                    cwd=root, capture_output=True, text=True,
                    timeout=60)
                self.assertEqual(result.returncode, returncode,
                                 result.stderr)
                self.assertEqual(
                    "SyntaxWarning" in result.stderr
                    or "SyntaxError" in result.stderr, shown,
                    result.stderr)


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
