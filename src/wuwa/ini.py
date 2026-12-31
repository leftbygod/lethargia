"""Ordered, bounded INI declarations. No Python or shader execution."""
from dataclasses import dataclass, replace
from functools import lru_cache
import re


@dataclass(frozen=True)
class Command:
    line: int
    op: str
    arg: str
    comment: str = ""


@dataclass(frozen=True)
class Section:
    file: str
    scope: str
    name: str
    commands: tuple[Command, ...]
    label: str = ""
    note: str = ""
    authored_scope: str = ""

    @property
    def fields(self):
        return {c.op: c.arg for c in self.commands}

    @property
    def component(self):
        match = re.fullmatch(r'textureoverridecomponent(\d+)', self.name)
        return match[1] if match else None


class Source(str):
    """Keep authored comments for labels alongside the linked declarations."""
    def __new__(cls, text, sections, file):
        result = super().__new__(cls, text)
        result.sections = sections
        result.file = file
        return result


@lru_cache(maxsize=12)
def parse(text, file=''):
    scope = authored_scope = ''
    name = ''
    commands = []
    sections = []
    label = note = preceding = ''
    for number, raw in enumerate(text.splitlines(), 1):
        content, separator, comment = raw.partition(';')
        line = content.strip().lower()
        if not line:
            preceding = comment.strip()
            continue
        if line.startswith('[') and ']' in line:
            if name or commands:
                sections.append(Section(file, scope, name, tuple(commands), label, note))
            name = line[1:line.index(']')].strip()
            label = content.strip()[1:line.index(']')].strip()
            note = preceding
            preceding = ''
            commands = []
            continue
        if line.startswith(('if ', 'elif ', 'else if ')):
            op = 'if' if line.startswith('if ') else 'elif'
            arg = line.split('if ', 1)[1].strip()
        elif line in ('else', 'endif'):
            op, arg = line, ''
        else:
            op, sep, arg = line.partition('=')
            if not sep and not re.fullmatch(r'(?:persist\s+global|global(?:\s+persist)?)\s+\$\w+', op):
                continue
            op, arg = op.strip(), arg.strip()
        if op == 'namespace':
            scope = arg.strip('\\')
            authored_scope = content.partition('=')[2].strip().strip('\\')
        if op == 'key' and not arg and separator and not comment:
            arg = 'vk_oem_1'
        commands.append(Command(number, op, arg, comment.strip()))
        preceding = ''
        if number > 150000 or len(line) > 16384:
            raise ValueError('INI limit')
    if name or commands:
        sections.append(Section(file, scope, name, tuple(commands), label, note))
    if scope:
        sections = [replace(section, scope=scope, authored_scope=authored_scope) for section in sections]
    return tuple(sections)


def declarations(source):
    for section in own(source):
        for command in section.commands:
            match = re.fullmatch(r'(?:persist\s+global|global(?:\s+persist)?)\s+\$(\w+)', command.op)
            if match:
                yield match[1], command.arg


def components(source):
    return [s for s in own(source) if s.component is not None]


def guarded(source, root):
    """Yield the enclosing predicates for each operation, following local calls."""
    sections = program(source)
    budget = 250000

    def visit(section, outer, stack):
        nonlocal budget
        if section in stack or len(stack) >= 24:
            return
        guards = []
        for command in section.commands:
            budget -= 1
            if budget < 0:
                raise ValueError('Command limit')
            if command.op == 'if':
                guards.append(command.arg)
            elif command.op in ('elif', 'else') and guards:
                guards[-1] = command.arg
            elif command.op == 'endif' and guards:
                guards.pop()
            else:
                predicates = outer + tuple(guards)
                yield command, predicates
                if command.op == 'run' and command.arg.startswith('commandlist'):
                    target = lookup(sections, section, command.arg)
                    if target:
                        yield from visit(target, predicates, stack + (section,))

    yield from visit(root, (), ())


def link(documents):
    parsed = [(file, text, parse(text, str(file))) for file, text in documents]
    sections = tuple(section for _, _, group in parsed for section in group)
    if len(sections) > 8192:
        raise ValueError('Section limit')
    return [(file, Source(text, sections, str(file))) for file, text, _ in parsed]


def program(source):
    return source.sections if isinstance(source, Source) else parse(source)


def own(source):
    file = getattr(source, 'file', '')
    return [s for s in program(source) if s.file == file]


def qualified(section):
    if not section.scope or '\\' in section.name:
        return section.name
    for prefix in ('resource', 'commandlist', 'customshader'):
        if section.name.startswith(prefix):
            return prefix + '\\' + section.scope + '\\' + section.name[len(prefix):]
    return section.name


def lookup(sections, caller, name):
    local = [s for s in sections if s.file == caller.file and s.name == name]
    if len(local) == 1:
        return local[0]
    matches = [s for s in sections if qualified(s) == name or
               (s.name == name and s.scope == caller.scope)]
    return matches[0] if len(matches) == 1 else None


def encode(source):
    # Only declarations used by the live evaluator cross the process boundary.
    allowed = ('if', 'elif', 'else', 'endif', 'run', 'drawindexed', 'ps-t', 'resource',
               'this', 'vb', 'ib', 'match_format', 'blend', '$', 'local $')
    sections = [s for s in program(source) if not s.name.startswith(('key', 'resource'))]
    return [getattr(source, 'file', ''), [
        [s.file, s.scope, s.name, [[c.line, c.op, c.arg] for c in s.commands
                                   if c.op.startswith(allowed)]]
        for s in sections]]


def decode(data):
    file, sections = data
    return Source('', tuple(Section(f, scope, name, tuple(Command(*c) for c in commands))
                            for f, scope, name, commands in sections), file)
