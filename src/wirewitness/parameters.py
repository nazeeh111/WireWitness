"""Check a narrow parameter-diagnostic idiom that -noopt cannot elaborate.

A validation-only copy promotes each condition to a constant generate
guard. A true, unknown or nonconstant condition must fail. The hardware
copy empties each diagnostic process in place, retaining line numbers,
generate numbering and the ordinary conservative lowering of X values.
No optimized netlist from this preflight is used as the DUT.
"""

import re

from .common import Error, ProcessFailure, execute

# All of an initial block must consist of these guards. In particular no
# assignments, other tasks, directives, escaped strings or comments.
_BEGIN = re.compile(r"(?m)^[ \t]*initial[ \t]+begin[ \t]*\n")
_GUARD = re.compile(
    r"[ \t\n]*if[ \t]*\(([a-zA-Z0-9_ \t()+*%?!:~^&|<>=\'-]{1,1024})\)[ \t]*begin[ \t]*\n"
    r'[ \t]*\$error[ \t]*\([ \t]*"[^"\\/\n\x60]*"[ \t]*\)[ \t]*;[ \t]*\n'
    r"[ \t]*\$finish[ \t]*;[ \t]*\n[ \t]*end[ \t]*\n"
)
_END = re.compile(r"[ \t\n]*end[ \t]*(?=\n|$)")


def variants(text):
    """Create the check and lowering inputs without editing the source."""
    check, hardware = [], []
    pos = 0
    for start in _BEGIN.finditer(text):
        guards = []
        cursor = start.end()
        while part := _GUARD.match(text, cursor):
            expr = part[1]
            # An undecidable condition is also an error. The branch is
            # elaborated with the same -noopt that rejected the task.
            guards.append(f"((!({expr})) !== 1'b1)")
            cursor = part.end()
        end = _END.match(text, cursor)
        if not guards or end is None:
            continue
        both = text[pos : start.start()]
        # A generate-if can take this initial as its entire body. Keep one
        # self-contained item in both copies. Otherwise the following item
        # might be swallowed or an outer else rebound to our inner if.
        check.extend(
            [
                both,
                f"if ({' || '.join(guards)}) begin ",
                'initial begin $error("Invalid parameter"); $finish; end end else begin end',
                "\n" * text.count("\n", start.start(), end.end()),
            ]
        )
        hardware.extend(
            [both, start[0], re.sub(r"[^\n]", " ", text[start.end() : end.start()]), end[0]]
        )
        pos = end.end()
    return "".join(check) + text[pos:], "".join(hardware) + text[pos:]


def preflight(wd, files, hierarchy, yosys, budget, failure):
    """Run both elaboration checks before dropping any diagnostic."""
    if "Can't resolve task name " not in str(failure) or "$error" not in str(failure):
        raise failure
    checks = {}
    pending = {}
    for name in files:
        text = (wd / name).read_text()
        guard, hardware = variants(text)
        if text != hardware:
            checks[name] = guard
            pending[name] = hardware
    if not pending:
        raise failure
    # First require the unedited source to elaborate with its original
    # parameter diagnostics. Then validate the constant guards separately.
    for i, opts in enumerate(("", "-noopt")):
        if i:
            # Use the same filenames and line numbers as the original.
            for name, text in checks.items():
                (wd / name).write_text(text, encoding="utf-8")
        script = f"guard{i}.ys"
        (wd / script).write_text(f"read_verilog -sv -defer {opts} {' '.join(files)}\n{hierarchy}\n")
        try:
            execute([*yosys, script], cwd=wd, timeout=budget.remaining())
        except ProcessFailure as exc:
            raise Error(f"Parameter guard is active, unknown or unsupported. {exc}") from exc
    for name, text in pending.items():
        (wd / name).write_text(text, encoding="utf-8")
