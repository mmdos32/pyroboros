# Pyroboros 🐍

**A Python interpreter written in Python, from scratch.**

Named after the ouroboros — the snake that eats its own tail — because
Pyroboros can already run itself:

```bash
python3 pyroboros.py pyroboros.py -c 'print("nested:", 6 * 7)'
# nested: 42
```

It even survives a third level (give it ~40 seconds):

```bash
python3 pyroboros.py pyroboros.py pyroboros.py -c 'print("triple:", 1 + 1)'
# triple: 2
```

## How it works

Everything is hand-written in a single file, `pyroboros.py`:

1. **Lexer** — turns source text into tokens (including Python's
   indentation rules: `INDENT`/`DEDENT`).
2. **Parser** — recursive descent with precedence climbing; builds an AST.
3. **Evaluator** — tree-walking interpreter with lexical scoping,
   closures, classes, and its own object model.
4. **Bytecode VM** — plain functions whose bodies fit a supported
   subset (arithmetic, calls including `*args`/`**kwargs`
   unpacking, loops, unpacking displays, list/set/dict
   comprehensions, generator expressions, generator
   functions (`yield`/`yield from`), `async`/`await`
   (async functions and generators, `async for`/`async with`,
   async comprehensions and generator expressions),
   `try`/`except`/`except*`/`else`/`finally`, `with`, `del`,
   imports, `global`/`nonlocal`, `match`, nested `def`/`lambda`/`class`,
   attributes, subscripts
   including `obj[key] += ...`, f-strings, ...) are translated
   once to bytecode and run on a stack machine with locals in numbered slots. Anything
   outside the subset (star imports, ...) falls back
   to the tree-walking evaluator unchanged.

No `ast`, no `tokenize`, no `eval`/`exec`/`compile` from the host
Python — a test enforces this. The host only provides primitive values
(`int`, `str`, `list`, ...) and the standard library. Even the builtin
`compile()`/`eval()`/`exec()` inside interpreted programs are
implemented by Pyroboros itself.

## Usage

```bash
python3 pyroboros.py program.py     # run a file
python3 pyroboros.py -c 'print(1)'  # run a snippet
python3 pyroboros.py                # REPL
python3 pyroboros.py examples/demo.py
```

## What works in v0.60.0

- Numbers (int/float/complex, hex/oct/bin, underscores), strings,
  f-strings, bytes, lists, tuples, dicts, sets
- `if`/`elif`/`else`, `while`, `for` (with `else`), `break`/`continue`
- Functions: defaults, `*args`, `**kwargs`, keyword-only, lambda,
  closures, `global`/`nonlocal`, decorators, recursion
- Classes: inheritance with a real C3 method resolution order
  (diamond `super()` chains visit every class exactly once;
  inconsistent hierarchies, duplicate bases, metaclass conflicts
  and instance lay-out conflicts are rejected with CPython's own
  `TypeError` messages; `__mro__`, `mro()` and `__subclasses__()`
  included), `super()`, `property`, `classmethod`,
  `staticmethod`, dunder methods (`__add__`, `__eq__`, `__lt__`,
  `__len__`, `__iter__`, `__contains__`, `__getitem__`, ...),
  descriptors (`__get__`/`__set__`/`__delete__`/`__set_name__`),
  metaclasses (`__prepare__`/`__new__`/`__init__`/`__call__`,
  `__init_subclass__`), `__slots__`, `__new__`,
  `__getattribute__`/`__setattr__`/`__delattr__`/`__getattr__`;
  host metaclasses work too, so `abc.ABC` and `enum.Enum` behave
  like CPython
- `dataclasses`, implemented in Pyroboros itself (the host module
  cannot process interpreted classes): `@dataclass` with
  `init`/`repr`/`eq`/`order`/`unsafe_hash`/`frozen`/`match_args`/
  `kw_only`/`slots`, `field()` with `default_factory`, `InitVar`,
  `ClassVar`, `KW_ONLY`, `__post_init__`, inheritance, and
  `fields()`/`is_dataclass()`/`asdict()`/`astuple()`/`replace()`/
  `make_dataclass()`; host classes are delegated to the real
  module. `__class_getitem__` works too, and `hash()` honours
  interpreted `__hash__` (including `__hash__ = None`)
- Generators: `yield`, `yield from`, `send()`, `throw()`,
  `close()`, lazy generator expressions; PEP 479 like
  CPython -- a `StopIteration` (or subclass, or `next()` on
  an empty iterator) escaping a generator, genexp, coroutine
  or async generator body becomes a `RuntimeError`
  (`generator`/`coroutine`/`async generator raised
  StopIteration`, plus `StopAsyncIteration` for async
  generators) chained from the original, while one caught
  inside the body, thrown into a just-started body, or
  signalling a hand-written sub-iterator's `yield from`
  return value keeps its CPython meaning
- `async`/`await`: coroutines the real `asyncio` can drive
  (`asyncio.run`, `create_task`, `gather`, cancellation, locks,
  queues), `async for`, `async with`, async generators
  (including `asend()`/`athrow()`/`aclose()`),
  async comprehensions, custom `__await__`, and the
  `aiter()`/`anext()` builtins (with default). Async
  generators are finalized like CPython: dropping an iterated
  one (or breaking out of `async for`) schedules its
  `aclose()` on the loop, one still held when `asyncio.run`
  ends is closed by `shutdown_asyncgens()`, and
  `sys.set_asyncgen_hooks()` firstiter/finalizer hooks are
  honoured (a never-iterated or finished generator is not
  finalized). Driving an async generator while another step
  is running, or reusing a finished step/coroutine, raises
  `RuntimeError` like CPython, and `__del__` runs on
  refcount drop (gc for cycles)
- Comprehensions (list/set/dict/generator), slicing, unpacking,
  starred assignment, chained comparisons, ternary expressions,
  walrus operator (`:=`)
- `match`/`case`: literal, capture, wildcard, or, sequence (with
  `*rest`), mapping (with `**rest`), class patterns
  (`__match_args__` and keyword), `as` patterns, and guards
- Tracebacks with file, line and function for every frame, including
  through generators; runtime errors are real catchable exceptions
  (`NameError`, `AttributeError`, `TypeError`, ...). Exception
  chaining matches CPython: `__context__` is recorded for anything
  raised while handling another exception (in `except`/`finally`
  bodies, `__exit__`, handler-type evaluation, callees, and
  generators/coroutines resumed inside a handler -- a body parked
  in its own `except` keeps that one), `raise ... from ...` /
  `from None` set `__cause__`/`__suppress_context__` (manual
  assignment is validated too), `sys.exception()`/`sys.exc_info()`
  report the handled exception, chained tracebacks print the
  "During handling..." / "direct cause" banners, and `next()` on a
  hand-written iterator propagates a `StopIteration` subclass with
  its real type (iteration and `yield from` still end on it)
- Exact scoping like CPython: a name assigned anywhere in a function
  is local everywhere in it (`UnboundLocalError`), class namespaces
  are invisible to methods, comprehension targets do not leak;
  annotations are stored in `__annotations__`
- `try`/`except`/`else`/`finally`, custom exceptions, `with`,
  `assert`, `del`
- Exception groups and `except*` (PEP 654) like CPython:
  `ExceptionGroup`/`BaseExceptionGroup` (implemented in
  Pyroboros itself, since a host group cannot hold interpreted
  sub-exceptions; a host group from library code such as
  `asyncio.TaskGroup` splits too) with `message`/`exceptions`
  (read-only), `subgroup()`/`split()`/`derive()` (type, tuple
  or callable conditions), CPython's construction validation,
  and group tracebacks with the sub-exception tree. Each
  `except*` handler splits the remaining group -- nesting and
  messages preserved, a non-group exception wrapped first and
  re-raised plain when nothing matches -- handler types are
  evaluated in order interleaved with the handlers,
  `sys.exception()` is the matched subgroup, exceptions raised
  in handlers are collected with the unhandled remainder (a
  single one propagates plain, several form a group with an
  empty message, a bare `raise` merges its subgroup back into
  the remainder), matched/remainder parts keep the original
  `__cause__`/`__context__`, and the syntax rules match too
  (no bare `except*`, no mixing `except` and `except*`, no
  `break`/`continue`/`return` in an `except*` block, catching
  a group type with `except*` is a `TypeError`). Interpreted
  exception instances now also `repr` like CPython
  (`MyErr(1)`, not `<MyErr object>`)
- Everyday parity with CPython: f-string debug specifiers
  (`f"{x=}"` prints the expression text as written, then the
  `repr`, unless a conversion or format spec says otherwise;
  strings with braces/colons inside a field work too),
  trailing-dot floats (`5.`, `5.e2`, `5.j`), starred targets
  in `for` and comprehensions (`for a, *b in ...`), `in`
  through `__iter__` or the `__getitem__` sequence protocol
  with element `__eq__` honoured in containers (identity
  counts as equal, so `nan in [nan]`), reflected comparisons
  (`1 == obj`, subclass-on-the-right priority) and container
  equality/ordering with interpreted `__eq__`/`__lt__`,
  recursive container `repr` with CPython's placeholders
  (`x = []; x.append(x)` prints `[[...]]`), `reversed()`
  over the `__len__`/`__getitem__` sequence protocol, and
  `globals()`/`locals()`/`vars()`/`dir()` for the running
  frame (module and class scopes are the live dict, function
  locals are a snapshot including free variables and the
  `__class__` cell; `eval`/`exec` with no dicts see the
  caller's scope, like CPython)
- PEP 695 type parameters and type aliases like CPython:
  `type Alias = int`, `type L[T] = list[T]` (the value is lazy --
  recursive aliases work, an undefined name only fails when
  `__value__` is read, and it is cached), generic functions
  (`def f[T: int, *Ts, **P](x: T, *a: *Ts, **k: P.kwargs) -> T`,
  including `async def` and generic methods), and generic
  classes (`class C[T](list[T])` implicitly inherits
  `typing.Generic`, `__orig_bases__`/`__parameters__`/
  `__type_params__` included, `C[int]` is a generic alias with
  `__origin__`/`__args__` and CPython's argument-count check,
  calling it builds an instance). Bounds and constraints
  (`T: int`, `T: (int, str)`) are lazy too; the type-parameter
  scope is visible to annotations, bases, the class body and
  methods, but not to defaults or decorators, exactly like
  CPython, and duplicate parameters or a bound on `*Ts`/`**P`
  are `SyntaxError`s. Subscripting a subclass of a generic
  class, old-style `Generic[T]` bases and `list[int]`-style
  builtin aliases work too, and `type` stays usable as an
  ordinary name. Function annotations are now evaluated and
  stored in `__annotations__` (defaults first, then
  annotations, like CPython), and
  `from __future__ import annotations` stores them as strings.
  Generic functions still run on the bytecode VM; a nested
  generic class or a `type` statement inside a function keeps
  that function on the tree-walker
- PEP 604 union types: `int | str`, `C | None`, `list[int] | str`,
  `Alias | str`, `T | int` -- flattened and deduplicated like
  CPython, with `__args__`/`__parameters__`, equality and hash
  matching `typing.Union[...]` in either order, and
  `isinstance`/`issubclass` against a union (a parameterized
  generic member is CPython's `TypeError`, in member order).
  A union of plain host types is the real `types.UnionType`;
  one with an interpreted class, generic alias, type alias or
  type parameter stands in with the same repr
  (`__main__.C | int`), `type()` and `dir()`. The typing flavour
  works too: `typing.Union[C, int]`, `typing.Optional[C]`,
  `typing.Any | C`, `typing.Annotated[int, 5] | C` and a TypeVar
  union repr as `typing.Union[...]`/`typing.Optional[...]`.
  `typing.get_origin`/`get_args` recognise interpreted generic
  classes, alias subscripts and unions, and
  `isinstance(T, typing.TypeVar)` /
  `isinstance(Alias, typing.TypeAliasType)` answer like CPython.
  Typing constructs holding an interpreted class behave like
  CPython too: `typing.Annotated[C, 5]` (flattening nested
  `Annotated`, `__metadata__`), `typing.Callable[[C], int]`
  (and `collections.abc.Callable`), `typing.List[C]` /
  `Dict`/`Set`/`Tuple`/`Type`/`Sequence`/`Mapping` and the
  other generic aliases, `ClassVar`/`Final`/`Required`/
  `NotRequired`/`TypeGuard`/`Unpack`/`Concatenate`/`Literal`
  -- with CPython's repr (`typing.List[__main__.C]`, not
  `<class '__main__.C'>`), `__origin__`/`__args__`/
  `__parameters__`, equality and hash (`typing.List[C]` is not
  `list[C]`), validation errors, `|` unions in the typing
  flavour, `type()`/`dir()`, and subscripting one is
  CPython's "is not a generic class" `TypeError`.
  `typing.get_type_hints` strips `Annotated` (recursively,
  unless `include_extras=True`), `inspect.signature` formats
  the annotations like CPython, the constructs copy and pickle
  (through `operator.getitem`, like CPython), and using one as
  a base class works (`class MyList(typing.List[C])` inherits
  `list` and `typing.Generic`). Host-only arguments keep
  returning the exact host objects (`typing.List[int]` is the
  host's own)
  A metaclass `__or__`/`__ror__` still wins over the union, and
  `except (ValueError | TypeError)` is CPython's
  catching-classes `TypeError`. Unions copy and pickle
  (through `functools.reduce(operator.or_, ...)`, like CPython)
- `typing.TypedDict` and `typing.Protocol` with interpreted
  classes, like CPython: TypedDict class syntax, the functional
  syntax, `total=False`, `Required`/`NotRequired` (also inside
  `Annotated`), single and multiple inheritance merging
  `__annotations__`/`__required_keys__`/`__optional_keys__`/
  `__total__` (the real bases are `(dict,)` or
  `(Generic, dict)`), generic TypedDicts (`GTD[int](v=1)`,
  PEP 695 parameters included), calling one builds a plain
  `dict` with no runtime key validation, `typing.is_typeddict`,
  `typing.get_type_hints` (stripping `Required`/`NotRequired`
  and `Annotated` unless `include_extras=True`, string and
  `__future__` annotations stored as `ForwardRef`s), and
  `isinstance`/`issubclass` against a TypedDict is CPython's
  "TypedDict does not support instance and class checks"
  `TypeError` (in tuples, unions and `match` class patterns
  too). Protocols check structurally: a
  `@runtime_checkable` protocol's `isinstance` looks for its
  members (methods and data members, inherited protocol
  members included, a member set to `None` only counting for
  data members, `__getattr__` not counting) on interpreted and
  host instances alike, `issubclass` does the same for
  method-only protocols (non-method members are CPython's
  `TypeError`), a non-runtime-checkable protocol raises
  CPython's `TypeError` for both checks, protocols inheriting
  protocols and generic protocols (`Protocol[T]`, PEP 695)
  work, and instantiating a protocol or inheriting a protocol
  from a non-protocol is rejected like CPython. A plain
  `dict`/`list`/... subclass subscripts like CPython too
  (`class D(dict): D[int]` is a `types.GenericAlias`)
- `functools.singledispatch`, `singledispatchmethod` and
  `total_ordering`, implemented in Pyroboros itself (the host
  module cannot see interpreted classes: registering an
  `x: int` annotation or an interpreted class failed, and
  `total_ordering` wrote its generated comparisons where
  instance lookup never reads): registration by class, by
  annotation (string and `__future__` annotations evaluated
  like `typing.get_type_hints`), by union (`int | str`,
  `typing.Union[...]`/`Optional[...]`), dispatch through
  the class MRO with implicit ABC matches woven in
  (`collections.abc.Mapping`/`Iterable`, virtual subclasses,
  runtime-checkable protocols, ambiguous dispatch is
  CPython's `RuntimeError`), `dispatch()`/`registry` (a
  mappingproxy whose keys display like CPython's and answer
  `int in f.registry`), and CPython's `register()` error
  messages. `singledispatchmethod` works on plain methods,
  `classmethod`s and `staticmethod`s, including abstract
  methods in an ABC. `total_ordering` fills in the missing
  comparisons from any one root (`__lt__`/`__le__`/`__gt__`/
  `__ge__`, inherited roots and host-type subclass roots
  included), with `NotImplemented` and `__eq__` handling
  like CPython; a class with no ordering root is CPython's
  `ValueError`. The rest of `functools` (`partial`,
  `lru_cache`, `wraps`, `cached_property`, ...) keeps its
  host identity and already worked through the host
  protocol slots
- `typing.NamedTuple`, implemented in Pyroboros itself (the
  host metaclass cannot see interpreted classes, and
  subclassing a `collections.namedtuple` class used to fail
  outright): the class syntax with annotated fields in order,
  defaults (`_field_defaults`, non-default-after-default is
  CPython's `TypeError`), methods/properties/classmethods in
  the body, `_fields`/`_make`/`_asdict`/`_replace`,
  `__annotations__`, `__match_args__`, `Point(x=1, y=0)` repr,
  tuple equality/hash/indexing/unpacking, immutability
  (field assignment is `AttributeError: can't set
  attribute`), construction by position and keyword with
  CPython's `__new__` argument errors, and field-name rules
  (no leading underscore, no keywords, no duplicates;
  `ClassVar`/`Final` annotations rejected like CPython).
  The functional syntax (`NamedTuple('Point', [('x', int)])`
  and `NamedTuple('Point', x=int)`) builds the same class.
  Generic NamedTuples work (`class Box(NamedTuple,
  Generic[T])`, PEP 695 parameters, `Box[int](...)`), and so
  does subclassing a NamedTuple or a `collections.namedtuple`
  class -- extra methods, an overridden `__new__`/`__init__`,
  `__slots__`, and CPython's rule that an annotated name in a
  subclass does not add a field. Instances copy, deepcopy
  and pickle (protocols 0-5) through `__getnewargs__`, encode
  as JSON arrays, and `inspect.signature`/`get_type_hints`
  see the field signature. The field descriptor reprs like
  `collections._tuplegetter` and pickles as one, though it
  is not an instance of the host class
- `contextlib.contextmanager`/`asynccontextmanager` and
  `operator.length_hint`, implemented in Pyroboros itself
  (the host `asynccontextmanager` assigned Pyroboros's
  traceback object to a host exception, which refuses it, so
  a body that raised got a `TypeError` instead of its own
  exception; the host `length_hint` cannot see an
  interpreted `__length_hint__` at all). Both follow
  CPython: a body raising `ValueError`/`RuntimeError`/
  `StopIteration`/`StopAsyncIteration`/a custom exception/
  `GeneratorExit`/`KeyboardInterrupt` propagates that very
  instance, suppression inside the generator works,
  "generator didn't yield/stop" `RuntimeError`s, manual
  `__exit__`/`__aexit__` before entering, docstrings,
  `type()`/`isinstance()` against
  `AbstractContextManager`/`ContextDecorator` (and the
  async pair), and decorator use -- including a decorated
  function raising a custom exception. The rest of
  `contextlib` (`suppress`, `closing`, `ExitStack`,
  `AsyncExitStack`, `redirect_stdout`/`stderr`,
  `nullcontext`, `aclosing`, `chdir`) and of `operator`
  keeps its host identity. `length_hint` honours
  `__length_hint__` with CPython's precedence (`__len__`
  first, a `TypeError` from `__len__` falls through to the
  hint) and validation (a non-int hint is a `TypeError`, a
  negative one a `ValueError`, the default is validated
  through `__index__` first). A custom exception raised in
  a callback a host iterator invokes
  (`itertools.takewhile`/`groupby`/`accumulate`/`starmap`/
  `filterfalse`, `enumerate`, `zip`, ...) is now caught by
  the matching `except` in `for` loops, comprehensions,
  starred displays, `in` and unpacking, instead of leaking
  as an internal wrapper; `enumerate`/`zip`/`map`/`filter`
  are lazy like CPython's (they used to materialise
  everything up front, so `enumerate(gen())` ran the
  generator before the first item was asked for), and a
  trailing-comma target unpacks (`a, = [1]`, `for a, in
  [[1]]`, `del a,`)
- `collections`/`heapq`/`bisect` host-interop edges:
  subclassing `Counter` works (its plain Python methods
  used to bind to the wrapper instance, whose `super()`
  check they fail, so any construction raised `TypeError`;
  they now bind to the real host value, and an `update`
  override is what `__init__` and the keyword-count path
  dispatch to, like CPython). A `defaultdict`/`Counter`
  subclass's `__missing__` override wins over the
  factory/`0` default, `defaultdict(list)` reprs as
  `defaultdict(<class 'list'>, {...})` (the factory used
  to show as the builtin wrapper it is stored as), and
  `copy()` of a `deque`/`OrderedDict`/`defaultdict`/
  `Counter` subclass answers the subclass -- running its
  `__init__` the way CPython's copy does -- as do
  `deque` `+`/`*` and `OrderedDict`/`defaultdict` `|`
  (Counter arithmetic still answers a plain `Counter`,
  like CPython). Host constructors honour an interpreted
  `__iter__`/`keys`/`__getitem__` override on their
  argument (`Counter`/`deque` over a list subclass whose
  `__iter__` differs, `OrderedDict`/`ChainMap` over a
  mapping whose `keys`/`__getitem__` differs, a custom
  exception from a `ChainMap` mapping propagating as
  itself), `deque`/`Counter` augmented assignment is in
  place, unbound host methods work on subclass instances
  (`OrderedDict.copy(od)`, `Counter.copy(c)`,
  `list.append(lst, x)`), and `heapq.heappush`/
  `bisect.insort` store the item they were given (an
  `int` subclass instance stays one, instead of being
  unwrapped to a plain `int`)
- `re`/`textwrap` host-interop edges: `re` is implemented
  in Pyroboros itself as an import shim (the host module
  rejected a `str`/`bytes` subclass as pattern or subject
  and a `repl` callable returning one): `compile`/`match`/
  `search`/`fullmatch`/`findall`/`finditer`/`split`/`sub`/
  `subn`/`escape` accept subclass instances, a compiled
  pattern's methods do too, `Pattern.pattern` and
  `Match.string` are the original objects (a `str` subclass
  stays one), the compile cache distinguishes a plain `str`
  pattern from a subclass one like CPython's, `repl`
  callables receive a `Match` and may return a subclass
  instance, and patterns copy/pickle through `re.compile`
  while matches refuse to pickle, like CPython. Plain
  Python library functions now receive host-type subclass
  payloads the way host constructors already did, so
  `textwrap.dedent`/`indent`/`shorten`, `os.path.join`,
  `html.escape` and `base64.b64encode` accept subclass
  instances; an unbound host method (`UserDict.get(d, k)`,
  `Mapping.get(d, k)`) still keeps its `self`, so its
  interpreted overrides dispatch like CPython
- `random`/`statistics` host-interop edges: `random` is
  implemented in Pyroboros itself as an import shim over
  the real `_random` core (the host module-level functions
  are bound to a host `_inst`, so `seed`/`sample` rejected
  subclass instances, and a `Random` subclass overriding
  `random()`/`getrandbits()`/`seed()` was ignored by every
  inherited method): `seed` accepts `str`/`bytes`/
  `bytearray`/`int`/`float` subclass instances,
  `sample`/`choice`/`choices`/`shuffle` accept subclass
  and registered sequences (overrides honoured, `shuffle`
  in place), subclass overrides drive `uniform`/`randint`/
  `sample`/`gauss`/every distribution and `seed()` during
  `__init__`, the `_randbelow` variant follows
  `__init_subclass__` like CPython, and subclass instances
  copy/pickle as the subclass with their state.
  `statistics` mean/harmonic_mean/pvariance/variance/
  pstdev/stdev/fmean/geometric_mean/correlation/
  covariance/linear_regression are implemented in
  Pyroboros itself too: `int`/`float`/`Decimal`/`Fraction`
  subclass data works with CPython's result types (a
  `MyInt` mean is a `MyInt` when integral, a `MyDec` mean
  a plain `Decimal`), where the host module died on
  subclass instances. A host-type subclass instance now
  shares its payload's `__dict__` when it has one, so
  `gauss_next`, custom attributes, `__dict__` and `vars()`
  agree like CPython
- `pathlib`/`datetime`/`string` host-interop edges:
  subclassing `pathlib.PurePosixPath`/`PurePath`/
  `PureWindowsPath`/`Path` works at all (its
  `@staticmethod __new__` was called with the first
  constructor argument as `cls`), with `parent`/`parents`,
  `with_suffix`/`with_name`/`with_stem`, `joinpath`, `/`
  from either side, `relative_to`, `absolute`, `cwd`/
  `home` and `repr` all keeping the subclass like
  CPython; `date`/`datetime` +/- `timedelta` and
  `replace()` keep the subclass too (`timedelta`
  arithmetic stays plain), and bound host methods accept
  subclass arguments (`strftime(MyStr)`,
  `date.fromisoformat(MyStr)`, `datetime.combine(MyDate,
  ...)`, `Formatter().format(MyStr)`, `'a,b'.split(MyStr)`)
  without losing stored-item identity
  (`list.append(MyInt)` still stores the `MyInt`).
  A `@staticmethod __new__(cls, ...)` receives `cls`
  like CPython (a `@classmethod __new__` gets it twice
  and raises CPython's `TypeError`), reflected payload
  operations work in host code (`'a' + MyStr('b')` inside
  library code, `operator.add(timedelta, MyDate)`), and
  an f-string field with no spec is `format(value, "")`,
  so a `__format__` override runs with the empty spec
  (while `Decimal`'s C `__format__` still formats the
  number, ignoring a `__str__` override)
- `decimal`/`fractions`/`uuid`/`ipaddress` host-interop
  edges: subclass `repr`s name the subclass (`MyUUID('...')`,
  `MyNet('10.0.0.0/8')`, `MyND(mu=0.0, sigma=1.0)`), address/
  interface +/- `int` and a network's `supernet()`/
  `subnets()`/`address_exclude()` keep the subclass (hosts
  and `network_address` stay plain), and a `__str__` override
  is what `repr`, `format` with an empty/`s` spec,
  `compressed` and an IPv4 `exploded` show, like CPython.
  Subclassing `IPv4Network`/`IPv6Network` works at all (its
  plain-Python methods build `self.__class__(...)`, which
  leaked the interpreter's wrapper and crashed `subnets()`,
  `copy` and `pickle`), `collapse_addresses` accepts address
  and network subclass instances (a merged supernet keeps
  the subclass), and `get_mixed_type_key` returns the
  subclass instance itself. `UUID(bytes=MyBytes(...))` and
  the other keyword forms accept subclass instances, a
  `Fraction` subclass's `super().__new__(cls, ...)` reaches
  `Fraction.__new__` (not `ABCMeta.__new__`), zero-argument
  `super()` works inside `@classmethod`/`@staticmethod`/
  `property` too, protocol 0/1 pickle of `UUID`/`NormalDist`
  subclass instances works, `copy.copy` of a `Context`
  subclass is the plain `Context` CPython answers, and host
  `TypeError`s name the subclass (`conversion from MyStr to
  Decimal`, `NormalDist.pdf` naming `MyDec` and a plain
  interpreted class alike) instead of the payload type or
  the wrapper
- `enum` mixed-in types, `weakref` and `string.Template`
  subclass edges: `class Status(str, Enum)`,
  `class M(int, Enum)`, `class Point(tuple, Enum)` and
  `bytes`/`float` mixins work (they crashed in enum's
  `__prepare__`), an interpreted mixin class before `Enum`
  keeps its methods/properties/`super()` on the members, a
  `MyStr(str)` or dataclass mixin works too, and the
  functional API accepts `type=str`/`type=Mixin` -- host
  metaclasses (`EnumType`, `ABCMeta`) now build the class
  from a real host stand-in of each interpreted base, with
  `__bases__`/`__mro__`/`isinstance` mapped back to the
  classes as written (so `class C(Mixin, ABC)` also rejects
  instantiation while a method is abstract). `weakref` is
  implemented in Pyroboros itself: a `__slots__` class
  without `'__weakref__'` raises CPython's `TypeError`
  naming the class, a `list` subclass instance can be
  weakly referenced (an `int` subclass cannot, and the
  error names the subclass), weakref `repr`s name the
  interpreted class, `obj.__weakref__` is the live
  reference, and `WeakValueDictionary`/`WeakSet`/`proxy`/
  `finalize` validate the same way. A `string.Template`
  subclass that changes `delimiter`/`idpattern`/
  `braceidpattern`/`flags` gets its pattern recompiled
  like CPython's `__init_subclass__` does, including
  subclass-of-subclass and `type()`-created subclasses
- Bound methods present like CPython: `repr(c.m)` is
  `<bound method C.m of <__main__.C object at 0x...>>`
  (instance, class and static methods, dataclass-generated
  methods, host-base plain-Python methods like
  `Counter.most_common`, builtin methods of subclasses like
  `MyList.append`, slot wrappers and method descriptors
  like `object.__init__`/`object.__dir__`), bound methods
  compare and hash by function and `__self__` identity,
  and `type()`/`isinstance()`/`inspect` answer
  `method`/`builtin_function_or_method`/`method-wrapper`
  as CPython does. `weakref.WeakMethod` works on
  interpreted bound methods (call rebuilds an equal bound
  method, `None` after the instance dies, CPython's
  equality/hash and error messages), and `weakref.proxy`
  presents as `ProxyType`/`CallableProxyType` with
  CPython's `<weakproxy at ... to C at ...>` repr,
  unhashable like CPython. Operator errors name the
  interpreted class (never the interpreter's own type):
  `statistics.median`/`quantiles` over a custom class,
  `fmean`/`geometric_mean`'s `must be real number, not X`,
  augmented-assignment and `** or pow()` symbols, a
  subclass's reflected operation wins over the base's,
  a declining dunder is called once, and comparison
  results pass through uncoerced like CPython
- Dict/set membership honours interpreted `__hash__`/`__eq__`
  everywhere, like CPython: `d[K(1)]`, `d.get`/`pop`/`setdefault`/
  `update`, `dict.fromkeys`, set algebra and augmented assignment
  (in place, so aliases see it), tuple keys, `frozenset`, dict
  views, `list.remove`/`count`/`index`, `min`/`max`, and host
  library code that hashes or compares your objects
  (`collections.Counter`, `heapq`) all see the same equality.
  Defining `__eq__` without `__hash__` makes instances
  unhashable (`__hash__` is `None`, a subclass that redefines
  `__eq__` alone loses an inherited hash, frozen dataclasses
  still get their generated hash), `__hash__` return values are
  validated and normalized like CPython (`-1` becomes `-2`, a
  huge int is hashed as an int, a non-int is a `TypeError`), and
  identity still counts as equal inside containers even when
  `__eq__` returns `False` for the object itself
- Host-type subclassing like CPython: `class MyInt(int)`,
  `class MyStr(str)`, `class MyList(list)`, `class MyDict(dict)`
  (and `float`/`tuple`/`set`/`frozenset`/`bytes`/`bytearray`/
  `complex`, plus solid library types such as
  `collections.OrderedDict`, `decimal.Decimal` and
  `datetime.datetime`) instances carry a real host value, so
  construction (`MyInt("10", 16)`, `MyDict(a=1)`), arithmetic
  and comparison (plain host results, `MyInt(5) + 1 == 6`),
  methods (`MyStr("hi").upper()`, `MyList.append`, bound and
  unbound), `len`/iteration/contains/subscripts (including
  `__missing__`), in-place augmented assignment for the
  mutable types (aliases see it, identity is kept), hashing
  and dict/set membership (`{MyInt(5): "x"}[5]`), `str`/`repr`/
  `format` (including `f"{MyInt(5):03d}"` and subclass-name
  reprs like `OD({'a': 1})`), `match` class patterns
  (`case MyInt(x)`), and `isinstance`/`issubclass` all behave
  as CPython. User `__new__`/`__init__` combine with the host
  type's exactly like CPython (`super().__new__(cls, v)`,
  a list subclass whose `__init__` never calls
  `super().__init__()` stays empty, extra `__new__` arguments
  are kept), custom dunders win over the host slot (a
  `__repr__`-only int subclass strs through it, a str
  subclass does not; `__eq__` without `__hash__` is
  unhashable; a dunder returning `NotImplemented` falls back
  to the host slot), `__slots__` follows CPython (empty slots
  on `int`, nonempty rejected for `int`/`tuple`/`bytes`
  subtypes), host classmethods return the subclass
  (`MyDict.fromkeys`, `MyInt.from_bytes`), and host type
  constructors accept the instances (`collections.Counter`,
  `math.sqrt`). The `__index__` protocol works too
  (`[10, 20][obj]`, `range(obj)`)
- `json`, implemented in Pyroboros itself (the host encoder
  cannot see interpreted objects, so it rejected host-type
  subclass instances): `dump`/`dumps`/`load`/`loads`,
  `JSONEncoder`/`JSONDecoder` (subclassable -- an overridden
  `default`/`encode`/`iterencode`/`decode` is honoured, and an
  explicit `default=` still wins over the class method),
  `JSONDecodeError` with CPython's messages and positions.
  Host-type subclass instances encode as their host value
  (`MyInt(3)` as `3`, including as dict keys), a dict
  subclass's `items()` and a list/tuple subclass's `__iter__`
  override are honoured the way CPython honours them (a
  `keys()` override is ignored), `default`/`object_hook`/
  `object_pairs_hook`/`parse_int`/`parse_float`/
  `parse_constant` may be interpreted callables, and
  `indent`/`separators`/`sort_keys`/`skipkeys`/`ensure_ascii`/
  `allow_nan`/`check_circular` behave like CPython -- down to
  `iterencode`'s chunk boundaries, partial writes before an
  encoding error, and the decoder hooks being captured when
  the decoder is built. `json.encoder`/`json.decoder`/
  `json.scanner` are the same objects as `json`'s
- `copy`, implemented in Pyroboros itself (the host module cannot
  see interpreted objects, so `deepcopy` died on the instance
  bookkeeping and a shallow copy aliased the instance `__dict__`):
  `copy`/`deepcopy` with CPython's atomic types, list/dict/tuple
  dispatch (shared and cyclic structures keep their shape through
  the memo, which is honoured and kept alive like CPython's),
  `__copy__` (looked up on the class) and `__deepcopy__` (looked
  up on the instance, so an instance attribute counts -- the same
  asymmetry as CPython), `copyreg.dispatch_table` (the very same
  dict, so registering a reducer for an interpreted class works),
  and reconstruction from the reduce tuple. Interpreted instances
  now have `object.__reduce_ex__`/`__reduce__`/`__getstate__` like
  CPython (they were missing before): a user `__reduce__` wins at
  every protocol, `__getstate__`/`__setstate__`, `__slots__` state,
  `__getnewargs__`/`__getnewargs_ex__`, exceptions and groups
  (args plus state, `__cause__`/`__context__` not copied), and
  host-type subclasses adapt their payload's reduce tuple (a list
  subclass carries its items and `__dict__`, an int subclass its
  value, a `timedelta` subclass loses its `__dict__` exactly as in
  CPython). Host values reconstruct from their own reduce tuple
  too, so an `OrderedDict`/`deque`/`defaultdict` holding
  interpreted objects deep-copies, a `Decimal` subclass copy is
  the instance itself, bound methods copy with their `__self__`
  (deepcopy copies the instance too), and modules, generators,
  coroutines and `staticmethod`/`classmethod` objects raise
  CPython's `cannot pickle ...` `TypeError`. A frozen slots
  dataclass gets the generated `__getstate__`/`__setstate__` pair
  CPython gives it, so it deep-copies, and a `set` subclass reprs
  with its name (`MySet({1})`)
- `pickle`, implemented in Pyroboros itself (the host module
  cannot see interpreted objects, so `dumps` died on the instance
  bookkeeping): protocols 0-5 with CPython's opcodes, framing and
  memoization, so the bytes match for ordinary values.
  Interpreted classes and functions pickle by module + qualname
  (looked up in the interpreted modules, `__main__` included;
  local objects are rejected like CPython), instances through
  the reduce protocol (`__reduce__`/`__reduce_ex__`,
  `__getstate__`/`__setstate__`, `__slots__` -- unpicklable
  before protocol 2 without `__getstate__`, as in CPython --
  host-type payloads, exceptions, dataclasses, enum members),
  bound methods through `getattr`, and host values through
  their own `__reduce_ex__`, whose arguments and state may hold
  interpreted objects. `Pickler`/`Unpickler` are subclassable
  (`persistent_id`/`persistent_load`, `reducer_override`,
  `find_class`, `dispatch_table`, `fast`, `clear_memo`),
  `copyreg.pickle` registrations are honoured, out-of-band
  buffers (`PickleBuffer`, `buffer_callback`, `buffers`) work,
  and loading resolves globals in the interpreted modules
  first -- `loads(dumps(int)) is int` -- then host modules,
  with `fix_imports` mapping protocol 0/1 names
  (`__builtin__`, `copy_reg`, ...) like CPython
- Private name mangling like CPython: an identifier of the form
  `__spam` (at most one trailing underscore) textually inside a
  class definition becomes `_ClassName__spam` -- class variables,
  methods and nested class/def names (the binding only;
  `__name__`/`__qualname__` keep the written name), attribute
  names, bare names, method parameters and locals (including
  functions nested inside methods), `global`/`nonlocal` names,
  import aliases, and `except ... as`, `match` capture, walrus
  and annotated-assignment targets. A subclass's `__x` is a
  different name from its base's, so private methods do not
  override. Keyword argument names (calls, class keywords,
  class-pattern keywords), strings, and PEP 695 type parameter
  names are not mangled -- a load of a type parameter keeps its
  written name unless a binding in the scope shadows it, and
  `from __future__ import annotations` still stores annotations
  exactly as written. Private `__slots__` entries mangle too
  (`__slots__ = ('__x',)` installs the `_C__x` member descriptor,
  also for a class built by a `type()` call; the conflict check
  and the `__getstate__` slot keys use the mangled name, and a
  base and subclass can each have their own `__x` slot), and a
  private dataclass field is `_C__x` in `repr`, `__match_args__`,
  `fields()` and the generated `__slots__`, exactly like CPython
- Host library interop: interpreted objects behave in host
  code the way CPython objects do -- the protocol slots
  (`__iter__`/`__next__`, `__len__`, `__contains__`,
  `__getitem__`/`__setitem__`/`__delitem__`, `__call__`,
  `__bool__`, arithmetic and reflected/inplace operators,
  `__index__`/`__int__`/`__float__`/`__format__`,
  `__enter__`/`__exit__`, `__await__`, attribute access)
  delegate to the interpreted class, so `itertools.chain`
  over an interpreted iterable, `operator.add`/`attrgetter`,
  `contextlib.ExitStack.enter_context`, `functools.partial`
  of an interpreted class, and `pprint` of interpreted
  instances all work, and an exception raised in interpreted
  code reaches a host `except` clause as itself
  (`Mapping.get`'s `KeyError` handling, `contextlib.suppress`,
  `Sequence.__iter__`'s `IndexError` stop). A host base
  class's mixin methods are inherited (`collections.abc`
  `Mapping.get`/`keys`/`items`, `Sequence.index`/`count`,
  `MutableSequence.append`/`pop`, `MutableMapping.update`,
  `MutableSet` in-place operators, with `Mapping`/`Set`
  equality and ordering comparing through `dict()`/`set()`),
  `isinstance`/`issubclass` honour the ABC `__subclasshook__`
  checks (`Iterable`, `Sized`, `Callable`, `Hashable`, ...),
  and `SomeABC.register(InterpretedClass)` registers a
  virtual subclass (propagating to the ABC's superclasses
  and to subclasses of the registered class)
- `inspect`, implemented in Pyroboros itself (the host module
  cannot see interpreted objects, so `inspect.signature`
  raised "no signature found for builtin" and `isfunction`
  said `False`): `signature`/`Signature.from_callable` for
  interpreted functions, lambdas, bound methods,
  classmethods/staticmethods, classes (metaclass `__call__`
  first, then the user-defined `__new__`/`__init__` chosen
  the way CPython chooses, host-base fallbacks like
  `signature(MyList)`), callable instances and classes,
  dataclasses (including `<factory>` defaults),
  `functools.partial`, `functools.wraps` chains
  (`follow_wrapped`, `unwrap` with cycle detection) and
  `__signature__` overrides (a `Signature`, a string, or a
  callable), with real `Signature`/`Parameter` objects so
  `bind()`/`bind_partial()` work; `getfullargspec` (which
  does not follow `__wrapped__`), `getcallargs` with
  CPython's argument order, the predicates (`isfunction`,
  `ismethod`, `isclass`, `ismodule`, `isbuiltin`,
  `isroutine`, coroutine/generator/async-generator
  function and object checks, `isabstract`, the descriptor
  predicates, `iscode`), `getmembers`/`getmembers_static`
  (no interpreter internals leak), `getattr_static`,
  `classify_class_attrs`, `getdoc`, `get_annotations`
  (`eval_str` included), `getmro`, `getclasstree`,
  `getfile`/`getsourcefile`/`getmodule`,
  `getsource`/`getsourcelines` from the recorded file and
  line, and `getgeneratorstate`. Docstrings are real now:
  module, class and function `__doc__` (a class or module
  without one gets `None`), functions carry a real
  `__dict__` for custom attributes (`functools.wraps`
  copies them), and `__defaults__`/`__kwdefaults__` can be
  read and reassigned with CPython's validation and
  alignment. `dir()` matches CPython for classes,
  instances, functions, bound methods, modules, `__slots__`
  classes, ABC instances and host-type subclasses, and
  `type()`/`isinstance()` recognise functions, bound
  methods, modules and the `staticmethod`/`classmethod`/
  `property` descriptors. Functions also expose
  `__code__` (`co_name`, `co_varnames`, arg counts,
  `co_filename`, `co_freevars`, `co_names`, ...),
  `__globals__`, `__closure__` cells and `__get__`
- Interpreted frame objects: `inspect.currentframe()`,
  `inspect.stack()`/`trace()`/`getouterframes()`/
  `getinnerframes()`/`getframeinfo()`/`getargvalues()`/
  `getclosurevars()`, `sys._getframe(depth)` and
  `sys._current_frames()` all answer with real frames for
  interpreted code -- module, class body, function/lambda
  (tree-walker and bytecode VM), closures, inlined
  comprehensions (targets show in the enclosing frame's
  locals, like CPython 3.12), generator expressions, and
  parked generator/coroutine/async-generator bodies
  (`gi_frame`/`cr_frame`/`ag_frame` exist before the body
  starts and become `None` when it finishes; a running
  generator's `f_back` is its resumer, an awaited
  coroutine's is its awaiter). Frame identity matches
  CPython (`currentframe() is currentframe()`, a callee's
  `f_back` is the caller's frame object, host/shim frames
  never appear), `f_lineno` tracks execution, `f_locals`
  is the live dict for module/class scopes and CPython's
  re-synced snapshot dict for functions (writing a real
  local is overwritten, a new key persists without
  binding), `f_globals`/`f_builtins`/`f_code` (the very
  object `__code__` returns)/`f_trace`/`f_trace_lines`/
  `f_trace_opcodes` and `clear()` behave like CPython
  (clearing a suspended generator frame closes it), and
  exceptions carry a real `__traceback__` chain
  (`tb_frame`/`tb_lineno`/`tb_next`, `with_traceback()`,
  `sys.exc_info()`). `type(frame)`/`inspect.isframe()`
  and the frame/code/traceback reprs match CPython
- `traceback`, implemented in Pyroboros itself (the host
  module sees only the host exception state, so
  `format_exc()` printed `NoneType: None` and
  `extract_stack()` leaked interpreter-internal frames):
  `format_exc`/`print_exc`,
  `format_exception`/`print_exception` in both the
  single-argument and the old three-argument forms,
  `format_exception_only`, `extract_tb`/`extract_stack`,
  `format_tb`/`format_stack`/`format_list`,
  `print_tb`/`print_stack`/`print_list`, `walk_tb`/
  `walk_stack`, `clear_frames` and `print_last`, with real
  `FrameSummary`/`StackSummary` objects (tuple unpacking,
  `from_list`, `format_frame_summary`, `capture_locals`,
  the repeated-frame cutoff) and `TracebackException`
  (`from_exception`, `format(chain=...)`,
  `format_exception_only`, `stack`, `exceptions`, `print`).
  Only interpreted frames ever appear, source lines come
  from the program's own files through `linecache`, limits
  follow CPython (positive keeps the first frames, negative
  the last, `sys.tracebacklimit` is honoured), and the
  chaining banners, `chain=False`, `__suppress_context__`,
  exception-group trees (width/depth truncation included),
  `SyntaxError` filename/line/caret formatting, exception
  notes (`add_note` works on interpreted exceptions too)
  and the "Did you mean" suggestions for `NameError`/
  `AttributeError`/`ImportError` all match CPython.
  Tracebacks now also grow the way CPython's do as an
  exception propagates: frames above the catcher are not
  included, a stored exception re-raised later merges the
  new frames in front of its old traceback (a bare `raise`
  does not duplicate its frame, `raise e` does), and
  generator/coroutine/`except*` tracebacks match. An
  uncaught exception at the top level -- and in a thread --
  prints the same CPython-shaped traceback instead of
  interpreter internals
- `sys.settrace`/`sys.setprofile` actually run, on both the
  tree-walker and the bytecode VM: the global trace function
  gets `call` for every new interpreted frame (module, class
  body, function/lambda/method, genexp, `eval`/`exec`) and
  again when a generator/coroutine resumes, its return value
  becomes the frame's local trace function, and the local one
  gets `line` (honouring `f_trace_lines`), `exception` (with
  the `(type, value, traceback)` triple, once per propagation
  per frame) and `return` (the return/yielded value, or
  `None` when the frame exits by exception -- a yield parks
  like a `return`, a resume re-enters like a `call`, and
  `close()` into a body with no `try` reports nothing, like
  CPython). Line sequences match CPython for typical
  statements, branches, loops (including the final test),
  `try`/`except`/`finally`, `with`, `match`, comprehensions
  and genexps. Assigning `frame.f_trace` starts/stops local
  tracing, `settrace(None)` stops (including the current
  frame, after that line, like CPython), trace
  functions are not traced themselves, and an exception in a
  trace/profile function propagates and disables the hook.
  `setprofile` reports `call`/`return` for interpreted
  frames and `c_call`/`c_return`/`c_exception` for host and
  builtin callables (type constructors report none, like
  CPython). `threading.settrace`/`setprofile` set the
  defaults new threads inherit; `sys.settrace` in one thread
  does not leak into others. With no hook installed the
  checks are a couple of attribute reads per frame/line
- Imports: standard library modules, plus local `.py` files are
  interpreted by Pyroboros itself; `from module import *` honours
  the module's `__all__`
- A bytecode compiler + stack VM for plain functions in the
  supported subset (roughly 2x faster than the tree-walker alone
  on `fib`/loop benchmarks), with automatic fallback for the rest;
  tracebacks keep exact file/line/function through VM frames.
  Starred/`**` calls (`f(*args, **kwargs)`), unpacking displays
  (`[0, *xs]`, `{**d, 'y': 2}`) and subscript augmented assignment
  (`obj[key] += v`, with `obj`/`key` evaluated exactly once, also
  on the tree-walker) run on the VM. List/set/dict comprehensions
  are inlined on the VM too, with CPython's comprehension scope:
  targets shadow same-named locals, never leak, only the outermost
  iterable reads the enclosing scope, reading a target before its
  generator binds it is `UnboundLocalError`, and a walrus inside
  still binds the containing function. Generator expressions run
  on the VM too: the outermost iterable is evaluated (and
  `iter()` called) eagerly in the enclosing scope like CPython
  -- also fixed on the tree-walker, where module- and
  class-level genexps still run -- then the body is its own
  bytecode code object yielding lazily, closing over the cell
  environment so enclosing locals are read late, a walrus inside
  binds the containing function, and a lambda or nested genexp
  capturing a target sees one shared cell per target, exactly
  like a list comprehension. `try`/`except`/`else`/`finally` and
  `with` run on the VM too: a handler stack unwinds exceptions to
  the compiled handler/finally code (or calls `__exit__` and
  honours suppression), while `return`/`break`/`continue` compile
  the finally body and `__exit__` call inline on their way out --
  so a `break` in a finally still overrides a `return`, the
  handler name is deleted before the finally body runs, and a
  bare `raise` in a finally re-raises the pending exception, all
  like CPython. `del` (name/attribute/item) and
  `raise ... from ...` are on the VM as well. Imports inside
  functions (`import os.path`, `import x as y`,
  `from x import y`, including local modules and the
  `dataclasses` shim) and `global`/`nonlocal` reads, writes and
  `del` run on the VM too; an `except ... as e` name declared
  `global`/`nonlocal` is bound and deleted in that namespace on
  every exit path, like CPython (also fixed on the tree-walker).
  Star imports stay on the tree-walker. `match` statements inside
  functions run on the VM too: the subject, guards and case
  bodies are bytecode, the pattern test reuses the evaluator's
  matcher against a snapshot of the locals (so value and class
  patterns see the same names the tree-walker would), and
  captures land in their slots -- or the `global`/`nonlocal`
  namespace -- before the guard runs, staying bound if the
  guard fails, like CPython. Nested `def`/`lambda` run on the VM
  too: a local a nested function captures lives in a shared cell
  instead of a slot, so the closure sees later writes (late
  binding), its `nonlocal` writes are seen by the enclosing
  function, sibling closures share the cell, and recursion gets
  a fresh cell per activation -- all like CPython. Decorator
  expressions evaluate top to bottom, then the defaults, then
  decorators apply bottom to top (also fixed on the
  tree-walker), a `def`/`class` name declared `global` or
  `nonlocal` binds in that namespace, and zero-argument
  `super()` inside a nested function raises `RuntimeError`
  like CPython instead of silently working. A lambda inside a
  comprehension runs on the VM too: when it captures a
  comprehension target, the comprehension gets its own
  environment (fresh per execution) with one shared cell per
  target, so every lambda sees the last value exactly like
  CPython (a default argument still captures per iteration),
  nested comprehensions chain their environments, and the
  target still shadows a same-named local without leaking.
  Nested
  `class` statements run on the VM too: decorators, bases and
  keyword values are bytecode, then the class body runs over
  the same cell environment, so it reads enclosing locals,
  methods capture them with late binding (including `nonlocal`
  writes), and metaclass `__prepare__`/`__init_subclass__`
  see the same namespace as on the tree-walker. `__qualname__`
  is now the real qualified name everywhere (`f.<locals>.C`,
  `C.m`, ...), dataclass `repr` uses it too, and the implicit
  `__class__` cell works like CPython: methods and closures
  inside them see the defining class, a comprehension
  directly in the class body does not, and the cell is unbound
  while the body still runs. Generator functions run on the
  VM too: calling one binds the arguments (binding errors
  raise at call time, like CPython) and returns a lazy
  generator whose body is bytecode, parked at each `yield`;
  `send()` resumes it with a value, `throw()` raises at the
  yield point through the same handler stack (so
  `try`/`finally`/`with` behave as on the tree-walker),
  `close()` throws `GeneratorExit` in (a body that yields
  again gets `RuntimeError: generator ignored
  GeneratorExit`), and `yield from` delegates
  send/throw/close to the sub-iterator exactly like CPython,
  including passing the original `throw()` arguments on and
  returning its return value. Async functions and async
  generators run on the VM too: `await` parks the body on
  the same driver the tree-walker uses, so the real
  `asyncio` drives the bytecode (`run`, `create_task`,
  `gather`, cancellation, locks, queues); `async for` and
  `async with` compile too, with `__aexit__` awaited on
  every exit path including exception unwinding and
  cancellation, and suppression honoured. Async
  comprehensions inline like plain ones with awaited
  elements and conditions, and an async generator
  expression is a lazy bytecode body whose outermost
  iterable and `iter()`/`__aiter__()` run eagerly like
  CPython (also fixed on the tree-walker, where
  module-level genexps still run). `except*` runs on the VM
  too: the dispatch state (remaining group, handled leaves,
  exceptions collected from handler bodies) lives in a hidden
  slot, each handler type is bytecode evaluated in turn --
  even once nothing remains -- with the previous matched
  subgroup (or the original) as the handled exception, and
  an armed handler-stack entry collects whatever a handler
  body raises (a bare `raise` merges its subgroup back), so
  the remaining handlers still run and only the final
  combined raise crosses the `finally`, exactly like
  CPython; `yield`/`await` inside a handler, and
  `throw()`/`close()`/cancellation into one, collect the
  same way.

- Every builtin name CPython provides, including the ones
  that used to be missing: the full exception and warning
  hierarchy (`UserWarning`, `UnicodeDecodeError`,
  `IsADirectoryError`, ... -- subclassing a warning and
  passing it to `warnings.warn` works), `__debug__` as a
  compile-time constant that cannot be assigned to,
  `breakpoint()` (honouring `sys.breakpointhook` and
  `PYTHONBREAKPOINT`), `__build_class__`, and the site
  builtins `exit`/`quit`/`copyright`/`credits`/`license`/
  `help`. `compile()` is real: `eval`/`exec`/`single`
  modes, bytes source with coding cookies, `optimize`
  (asserts and docstrings stripped, `__debug__` folded),
  future-annotations inheritance and
  `PyCF_ALLOW_TOP_LEVEL_AWAIT` (the result is a coroutine
  the real `asyncio` drives); the code objects it returns
  run under `eval()`/`exec()`, as does a function's
  `__code__`. Syntax errors from `compile`/`eval`/`exec`
  (and from an imported local module) are real, catchable
  `SyntaxError` instances with `msg`/`filename`/`lineno`,
  and scope violations (`return`/`break`/`await` outside
  their scope) are `SyntaxError`s before anything runs.
  A provided globals dict is live and gains `__builtins__`
  like CPython, a restricted `__builtins__` really
  sandboxes name lookup, a distinct locals mapping is read
  and written by subscript, `import builtins` returns
  Pyroboros's own builtins (`builtins.len is len`), and
  modules carry CPython's dunders (`__package__`,
  `__spec__`, `__loader__`, `__cached__`, `__builtins__`).
  A host-raised `SystemExit`/`KeyboardInterrupt` (from
  `sys.exit()` or `exit()`) is catchable like CPython.

- Subclassing plain host classes whose methods call
  zero-argument `super()` -- `html.parser.HTMLParser`
  (`handle_starttag`/`handle_data`/... dispatch, `feed` in
  chunks, `convert_charrefs=False`, `getpos()`,
  `get_starttag_text()`, a `reset()` override calling
  `super().reset()`, class-attribute and property
  overrides) and `email.message.EmailMessage`
  (`set_content`/`add_alternative` parts are subclass
  instances, `copy`/`pickle` at every protocol) -- works
  like CPython: instances carry a real host subclass
  payload whose attribute access delegates back to the
  interpreted overrides. Subclass instances also survive
  the C-level containers that used to reject them:
  `os.environ`/`os.environb` subscript get/set/delete,
  `in`, `update`/`setdefault`/`pop` with a `str`/`bytes`
  subclass (a missing key's `KeyError` is still keyed by
  the subclass instance, and a plain `dict` still stores
  the instance itself), `xml.etree.ElementTree` element
  `text`/`tail`/`tag` assigned a `str` subclass
  (`tostring`/`write` work), and
  `EmailMessage.set_content`/`add_attachment` with
  subclass content, maintype, subtype and filename (the
  content-manager dispatch that raised `KeyError` on the
  wrapper now retries with the payload, as bound host
  methods already did on `TypeError`).


- `unittest` and `doctest`, implemented in Pyroboros itself
  (the host loader/finder cannot see interpreted test
  classes or docstrings, so both silently ran zero
  tests): `TestCase` discovery from a class, module,
  name, `unittest.main()` (including `-k`) and
  `discover()` over a directory tree (test modules are
  imported through the interpreter, broken imports
  become error tests, `load_tests` is honoured),
  `setUp`/`tearDown`, `setUpClass`/`tearDownClass`,
  `setUpModule`/`tearDownModule`, cleanups and class
  cleanups, `subTest`, skip/`expectedFailure` on methods
  and classes, custom `failureException` and `SkipTest`
  subclasses classified as failures/skips (not errors),
  `assertRaises`/`assertRaisesRegex` and
  `assertWarns`/`assertWarnsRegex` with interpreted
  exception/warning classes, `IsolatedAsyncioTestCase`
  with awaited `asyncSetUp`/`asyncTearDown`,
  `FunctionTestCase`, `TestSuite` composition, and
  result tracebacks with interpreted frames only.
  `unittest.mock` patching resolves its target through
  the interpreter (`patch('__main__.compute')`,
  `patch.object`, `patch.multiple`), and `spec`/
  `spec_set`/`autospec` accept interpreted classes,
  instances and functions (`isinstance(mock, Greeter)`
  included). `doctest.testmod()` (on `__main__` or an
  imported local module, `__test__` included),
  `testfile()`, `DocTestSuite`/`DocFileSuite`,
  `run_docstring_examples()` and `DocTestFinder` find
  module/class/method/property docstrings with
  CPython's filename and line numbers, and examples run
  through the interpreter in the test's globals with
  single-mode echo, `ELLIPSIS`/`NORMALIZE_WHITESPACE`/
  `SKIP`/`IGNORE_EXCEPTION_DETAIL`/`FAIL_FAST` and
  expected-exception matching; `DebugRunner` raises
  `DocTestFailure`/`UnexpectedException` like CPython.

- Generator/coroutine/async-generator introspection like
  CPython: `gi_yieldfrom` names the `yield from`
  sub-iterator while suspended in it (and is `None` while
  it runs), `cr_await`/`ag_await` name the awaited object
  once suspended on it, `gi_suspended`/`cr_suspended`/
  `ag_suspended` and the `*_running` flags track the
  body, `cr_origin` records the creation stack when
  coroutine origin tracking is on
  (`sys.set_coroutine_origin_tracking_depth()`, including
  a debug event loop), and the objects themselves present
  as CPython's: `type()`/`__class__`/`isinstance()` answer
  `types.GeneratorType`/`CoroutineType`/
  `AsyncGeneratorType` (an async generator's step
  awaitables are `async_generator_asend`/
  `async_generator_athrow`), `__name__`/`__qualname__`
  (writable, validated), `<generator object name at ...>`
  reprs, exact `dir()` lists with the interpreter's own
  fields hidden, read-only `gi_*`/`cr_*`/`ag_*` attributes
  and methods with CPython's error messages, no arbitrary
  attributes, `__getstate__()` is `None` and
  `__reduce__`/`__reduce_ex__` refuse to pickle, and
  error messages and `match` class patterns name the real
  types.

- Generator/coroutine finalization and warnings like
  CPython: a coroutine dropped before it was ever awaited
  warns `RuntimeWarning: coroutine 'name' was never
  awaited` at the dropping line (the renamed
  `__qualname__`, `cr_origin` creation stack and
  tracemalloc allocation traceback included, and
  `sys:1` at shutdown), dropping a started generator or
  coroutine closes it (`finally` blocks run, inner before
  outer through `yield from`, cycles collected by `gc`,
  and anything the `finally` raises or yields again is an
  ignored exception), and interpreter shutdown runs
  `atexit` handlers, then finalizes objects still alive,
  then clears module globals.  `throw()`/`athrow()` with
  the deprecated `(type, exc, tb)` signature warn
  `DeprecationWarning` at the caller (for `athrow()`, when
  it is created) and normalize/validate their arguments
  exactly like CPython, `coroutine.__await__()` returns a
  real `coroutine_wrapper` and `anext(it, default)` an
  `anext_awaitable`, driving a generator/coroutine from
  inside its own body raises `ValueError: ... already
  executing` instead of deadlocking, and the C methods
  (`send`/`throw`/`close`/`asend`/`athrow`/`aclose`, the
  step and wrapper methods, unbound descriptor calls like
  `types.GeneratorType.send(g, None)`) validate argument
  counts and keywords with CPython's messages.

- `SyntaxWarning`s like CPython, issued at compile time
  for whole programs, imported local modules, the REPL and
  `compile()`/`eval()`/`exec()` of source strings:
  invalid escape sequences in `str`/`bytes` literals
  (once per literal, f-string literal parts and format
  specs included, raw strings exempt, invalid octal
  escapes named as such, and octal escapes now decode
  like CPython), `"is"`/`"is not"` with a literal
  (`int`/`str`/`bytes`/`float`/`complex`/`tuple`,
  negatives and constant-folded literals included,
  `None`/`True`/`False`/`...` and list/set/dict displays
  exempt, `not x is 1` reading as `"is not"`), `assert`
  of a non-empty tuple, and tuple indices into a literal
  (`(1, 2)[0, 1]`).  Escape warnings come first in source
  order, then the rest in CPython's code-generation order
  (a class body before its bases, a `while` test and a
  `finally` block twice), and the warnings machinery is
  CPython's own: `-W always`/`ignore`/`error`,
  `warnings.simplefilter` and
  `catch_warnings(record=True)` all behave as they do
  for CPython, an `error` filter raises a `SyntaxError`
  with CPython's message, filename, line, offset and
  text, and malformed escapes (`'\x4'`, `'\N{NOPE}'`)
  are `SyntaxError`s with CPython's messages too

- Buffer protocol, `__bytes__`, `tzinfo`, `sqlite3`
  adapters, `print` pieces and `sys.unraisablehook` like
  CPython: an interpreted `__buffer__(flags)`/
  `__release_buffer__(view)` is honoured by
  `memoryview()`/`bytes()`/`bytearray()` and by host C
  consumers (`hashlib`, `zlib`, `base64`, `io` writes,
  `os.write`, bytes `join`) with CPython's flags and
  release timing (a child view keeps the exporter alive),
  `bytes()` honours `__bytes__` (including a `bytes`
  subclass override, which wins for `bytes()` while its
  `__buffer__` wins for `memoryview()`/`join`) and
  validates its return, `bytes`/`bytearray`/`memoryview`
  take their keyword forms with CPython's argument
  errors, and a writable `memoryview(bytearray(...))` or
  `memoryview(array(...))` mutates the original.  A
  `datetime.tzinfo` subclass instance works in
  `datetime`/`time` (`utcoffset`/`tzname`/`dst`/
  `fromutc`, `astimezone`, `replace`, `combine`,
  subclass-of-subclass, `__init__` state) and survives
  `copy`/`deepcopy`/pickle with its datetime.  `sqlite3`
  is implemented in Pyroboros itself for adapters:
  `register_adapter(InterpretedClass, fn)` (exact class
  only, like CPython), `__conform__(PrepareProtocol)`,
  `sqlite3.adapt()`, converters, and `int`/`str`/`float`/
  `bytes` subclass parameters binding as their host
  values, with unsupported parameters (including
  functions and classes) raising CPython's
  `InterfaceError` naming the class and parameter index.
  `print()` writes each argument, separator and end as
  separate pieces (converting each argument only when
  its turn comes), `sep=None`/`end=None` mean the
  defaults, and invalid `sep`/`end`/`file` raise
  CPython's `TypeError`/`AttributeError` messages.
  `sys.unraisablehook` is honoured for exceptions in
  `__del__`, generator/coroutine finalizers, weakref and
  `finalize` callbacks, `atexit` callbacks and
  `gc.callbacks`, with CPython's default format, hook
  argument fields, and hook-raising/non-callable-hook
  reports; `atexit` and `gc` are implemented in
  Pyroboros itself for this (the rest of both modules
  keeps its host identity)

- Plain host base classes handed back to their library
  like CPython: subclassing a plain Python library class
  (`configparser.BasicInterpolation`/
  `ExtendedInterpolation`/`Interpolation`,
  `argparse.ArgumentParser`/`Action`, `logging.Handler`/
  `Formatter`, `string.Template`, `ast.NodeVisitor`,
  `csv.Dialect`, `collections.UserDict`/`UserList`/
  `UserString`, ...) carries a real host-subclass payload
  whose attribute access delegates to the interpreted
  subclass, so library code that type-checks its argument
  (`ConfigParser(interpolation=...)` must be an
  `Interpolation` instance) accepts it and overrides
  (`before_get`/`before_set`, `emit`, `format`, a custom
  action's `__call__`, `visit_Name`) dispatch from host
  code, with `super()` calls, `__getattr__` and properties
  honoured and identity preserved where the library hands
  the object back (`cfg._interpolation is mine`,
  `handler.formatter is fmt`).  `zipfile.ZipInfo` and
  `tarfile.TarInfo` subclasses work the same way, slot
  state and all: `ZipFile.writestr(info, data)` and
  `TarFile.addfile(info, fileobj)` accept them (the
  library's mutations land on the instance), custom
  attributes live in a real `__dict__` (a `__slots__ = ()`
  subclass has none, like CPython), and `copy`/`deepcopy`/
  pickle keep filename/name, size, comment and custom
  attributes, with protocols 0/1 raising CPython's
  slots-without-`__getstate__` `TypeError`.  A bound host
  method that isinstance-checks its argument and takes
  the wrong branch for a subclass instance now retries
  with the payload on `AttributeError` too, surfacing the
  original error when the attribute is genuinely missing.
  `sys.intern` takes an exact `str` only: a `str` subclass
  instance is `TypeError: can't intern S`, other types
  name their class, and arity/keyword errors match
  CPython.
- `pydoc` and the builtin `help()` are implemented in
  Pyroboros itself (the host module documented the
  interpreter's wrapper types: `help(f)` said "Help on
  PyFunction", a class page listed the wrapper's own
  methods, and documenting a module crashed):
  `describe`/`render_doc`/`doc`/`help`, the text and HTML
  renderers, `resolve`/`locate`/`safeimport`/`importfile`,
  `allmethods`/`classname`/`getdoc` (comment blocks above a
  definition count, like CPython) and `writedoc` read the
  interpreted namespaces, with methods/classmethods/
  staticmethods/properties/data descriptors segregated by
  defining class, inherited sections for subclasses
  (dataclass, enum, ABC and host-base subclasses included),
  instances documented through their class, and builtin
  wrappers (`int`, `len`, ...) documented as the host
  builtins they stand for.  `inspect.getcomments` works
  the same way, and a dataclass without a docstring gets
  CPython's generated-signature `__doc__`.
- `dis` is implemented in Pyroboros itself too (the host
  module died on interpreted code objects, and `dis(len)`
  disassembled the interpreter's own builtin wrapper):
  `dis`/`get_instructions`/`Bytecode`/`code_info`/
  `show_code`/`findlabels`/`findlinestarts`/`stack_effect`
  compile the interpreted body with Pyroboros's own
  bytecode compiler and present its instructions, for
  functions, methods, classes and modules (member by
  member), source strings, `compile()` code objects,
  generators/coroutines and nested definitions (recursed
  into, `depth=0` suppresses), with CPython's
  "don't know how to disassemble ... objects" `TypeError`
  for builtins and plain values.  The opcode tables
  (`opname`/`opmap`/`hasarg`/...) describe Pyroboros
  bytecode: opcode numbers are Pyroboros's own, offsets
  are instruction indices, and names are CPython-like
  where they exist.  `co_consts` now lists the docstring
  and the literal constants the body itself loads, in
  first-use order.

- `sys.monitoring` (PEP 669) is implemented in Pyroboros
  itself (the host module reported the interpreter's own
  internals and never the interpreted program): tool ids
  0-5 with `use_tool_id`/`free_tool_id`/`get_tool`,
  `register_callback` (returns the previous callback),
  global and per-code-object local events, `DISABLE`
  (per location, until `restart_events()`), `MISSING`,
  and every event -- `PY_START`/`PY_RESUME`/`PY_RETURN`/
  `PY_YIELD`/`PY_UNWIND`/`PY_THROW`, `CALL` with
  `C_RETURN`/`C_RAISE` for host and builtin callables,
  `LINE`, `RAISE`/`EXCEPTION_HANDLED`/`RERAISE`,
  `STOP_ITERATION`, and `INSTRUCTION`/`JUMP`/`BRANCH`
  on the bytecode VM -- for module, class-body,
  function, genexp, generator, coroutine and async
  generator frames, on both the tree-walker and the VM.
  Callbacks are never monitored themselves, several
  tools can watch at once, and with no tool enabled the
  cost is one mask test at each hook point.  Offsets are
  Pyroboros instruction indices (line numbers on the
  tree-walker), not CPython bytecode offsets.

## Honest limitations

- **Speed**: still much slower than CPython. The bytecode VM
  covers a subset of functions; module-level code and
  functions using star imports still run on the
  tree-walker, and each generator/async item still crosses a
  thread handoff.
- Some CPython corner cases are still simplified (e.g. other host
  decorators that rewrite classes may not work on interpreted
  classes yet, `asdict()` does not deep-copy plain values,
  `f_trace_opcodes` is stored but no `opcode` trace events
  are generated, an `await` parks/resumes like a generator
  yield instead of CPython's `StopIteration` exception event
  in the awaiting frame, host library functions profile as
  `c_call` rather than appearing as their own traced frames
  (and are not traced), a same-line `while` reports one
  extra line event on its final test,
  `inspect.FrameInfo.positions` is
  `None` and
  tracebacks carry no caret anchors under the failing
  expression (no column tracking), code objects carry no
  host bytecode (`co_code` is empty; `dis` shows
  Pyroboros bytecode instead, with Pyroboros opcode
  numbering, no column positions, an estimated stack size,
  and tuple/set displays and nested code objects absent
  from `co_consts`), `compile()` with `PyCF_ONLY_AST` or an
  AST source is not supported, the default `breakpoint()`
  hook enters the host debugger, and a custom exception
  class instance
  crossing host library code is not caught by a host
  `except` naming that class -- host exception types are,
  an ElementTree element's `text`/`tail`/`tag` assigned a
  `str` subclass reads back as a plain `str`, and at the
  nested self-hosting level an `HTMLParser` subclass's
  handler overrides are not dispatched, though
  `EmailMessage` subclassing and the `os.environ`/
  ElementTree/email subclass values work there;
  doctest's unexpected-exception traceback shows the
  example frame instead of CPython's `doctest.py` exec
  frame, `doctest.debug`/`debug_src` still use the host
  debugger, mock `autospec` of an interpreted class
  does not enforce its methods' signatures,
  `memoryview(obj).obj` is the payload/wrapper rather
  than the interpreted instance, a `tzinfo` subclass
  finalizes only after a gc cycle (its payload keeps it
  alive), assigning `gc.callbacks = [...]` does not
  reach the collector, a `weakref.finalize` callback
  raising at interpreter shutdown is reported as
  unraisable instead of through `sys.excepthook`, and
  at the nested self-hosting level a `datetime` holding
  an interpreted `tzinfo` and `sqlite3` adapter
  registration do not work yet, though buffer/`__bytes__`,
  `print` pieces, unraisable reporting and subclass
  parameter binding do; likewise at the nested level a
  `configparser` interpolation override is not dispatched
  and `TarFile.addfile` with a `TarInfo` subclass instance
  fails, though `ZipFile.writestr`, `copy`/pickle of
  `ZipInfo`/`TarInfo` subclasses and `sys.intern`'s
  exact-`str` rule work there).
  PEP 695 type parameters/aliases are implemented in Pyroboros
  itself (the host `typing` objects evaluate eagerly);
  `isinstance` and `typing.get_origin`/`get_args` recognise
  them, and typing constructs holding them (or an interpreted
  class) stand in with CPython's repr and semantics.

## Tests

603 differential tests: every snippet must print exactly what CPython
prints, plus traceback tests and a self-hosting test (Pyroboros
running Pyroboros).

```bash
python3 -m unittest discover -s tests
```
