"""Ordered, bounded INI declarations. No Python or shader execution."""
from dataclasses import dataclass
from functools import lru_cache
import re


@dataclass(frozen=True)
class Command:
    line: int
    op: str
    arg: str


@dataclass(frozen=True)
class Section:
    file: str
    scope: str
    name: str
    commands: tuple[Command, ...]


class Source(str):
    """Keep authored comments for labels alongside the linked declarations."""
    def __new__(cls, text, sections, file):
        result = super().__new__(cls, text)
        result.sections = sections
        result.file = file
        return result


@lru_cache(maxsize=12)
def parse(text, file=''):
    match = re.search(r'(?im)^\s*namespace\s*=\s*([^;\s]+)', text)
    scope = match[1].lower().strip('\\') if match else ''
    name = ''
    commands = []
    sections = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.partition(';')[0].strip().lower()
        if not line:
            continue
        if line.startswith('[') and ']' in line:
            if name or commands:
                sections.append(Section(file, scope, name, tuple(commands)))
            name = line[1:line.index(']')].strip()
            commands = []
            continue
        if line.startswith(('if ', 'elif ', 'else if ')):
            op = 'if' if line.startswith('if ') else 'elif'
            arg = line.split('if ', 1)[1].strip()
        elif line in ('else', 'endif'):
            op, arg = line, ''
        else:
            op, sep, arg = line.partition('=')
            if not sep:
                continue
            op, arg = op.strip(), arg.strip()
        commands.append(Command(number, op, arg))
        if number > 150000 or len(line) > 16384:
            raise ValueError('INI limit')
    if name or commands:
        sections.append(Section(file, scope, name, tuple(commands)))
    return tuple(sections)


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
