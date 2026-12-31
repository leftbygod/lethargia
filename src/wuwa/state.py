"""Preview state and controls, shared by static and interactive previews."""
import re
from pathlib import Path

import viewer_forms as forms
import viewer_rules as rules
import viewer_options

def switches(path, source, values, state, profile=None, origin=None):
    """Only numeric cycles that affect a draw or a texture in this mesh."""
    from menu_maker import cycles

    profile = profile or forms.Profile()
    _, used = rules.dependencies(source)
    scope = rules.namespace(source)
    context = rules.context(source, values)
    controls = []
    display_targets = {name: target for target, name in profile.aliases.items()}
    seen = set()
    unsupported = []
    comments = {}
    authored = viewer_options.parts(path)
    rows = cycles(path, preview=True, unsupported=unsupported, comments=comments, source=source)
    if origin is not None and not scope:
        rows = [row for row in rows if Path(row[4]).parent == origin.relative_to(path)]
    skipped = bool(unsupported)
    for row in forms.counters(source, profile):
        rows.append(row)
        comments[row[2]] = '', ''
    for key, states in rules.menu_values(path, source, values, used):
        keys = ('$' + key,)
        rows.append((key.replace('_', ' '), '', keys, states, scope, ''))
        comments[keys] = '', ''
    if len(rows) > 128:
        skipped = True
    for name, hot, keys, states, namespace, condition in rows[:128]:
        if scope and namespace.lower() != scope and not namespace.lower().endswith('.ini'):
            continue
        names = [key[1:] for key in keys]
        if profile.inactive.intersection(names) or profile.flags.keys() & set(names):
            continue
        targets = {re.sub(r'_f[12]$', '', key) for key in names}
        if not (targets | set(names)).intersection(used) or not set(names) <= values.keys():
            skipped = True
            continue
        if not rules.guard(condition, context, scope):
            skipped = True
            continue
        key = ','.join(names)
        if key in seen:
            skipped = True
            continue
        seen.add(key)
        current = next((i for i, row in enumerate(states)
                        if all(values.get(k) == float(v) for k, v in zip(names, row))), -1)
        if key in state:
            current = state[key]
            if type(current) is not int or not 0 <= current < len(states):
                raise ValueError('Switch state')
            values.update(zip(names, map(float, states[current])))
        display_names = [display_targets.get(key, key) for key in names]
        display = viewer_options.describe(source, values, display_names, states, name, comments[keys], authored)
        if display['name'] == name and re.fullmatch(r'swapvar_toggle_\d+', key):
            display['name'] = viewer_options.key_hint(path, hot) or name
        controls.append(dict(key=key, hot=hot, current=current, count=len(states),
                             states=states, **display))
    return controls, skipped


