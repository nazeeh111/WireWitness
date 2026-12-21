"""Fixed total Boolean decoders. No synthesis or language restriction is assumed."""


# (name, number of clocks discarded after reset, event delay, expected states)
# Real rows retain the literal signed gates of previously exported observers.
def fixed(name, fill, delay, count, nodes, root, method="on-cover"):
    depths = {}
    for label in nodes:
        if isinstance(label, str):
            net, age = label.rsplit("@", 1)
            depths[net] = max(depths.get(net, 0), int(age))
    return {
        "name": name,
        "fill": fill,
        "delay": delay,
        "expected": count,
        "pins": [
            {"index": j, "net": key, "oldest": depths[key]} for j, key in enumerate(sorted(depths))
        ],
        "detector": {"method": method, "nodes": nodes, "root": root},
    }


def axil(d=1):
    """Retiming the *same* total one-clock Boolean alarm by d-1 stages."""
    terms = [
        f"reg_wr_en@{d - 1}",
        f"s_axil_awready@{d - 1}",
        f"s_axil_wready@{d - 1}",
        f"s_axil_awready@{d}",
        f"s_axil_wready@{d}",
    ]
    a, b = 1, 2
    for _ in range(1, d):
        a, b = b, a + b
    return fixed(f"axil_d{d}", d, d, b, terms + [[-3, -2], [-4, 5], [7, 8], [6, 9]], 10)


def qualify(samples=64):
    """All of the last samples require valid high and error low, including now."""
    nodes = []
    for age in range(samples):
        nodes.extend([f"error@{age}", f"valid@{age}"])
    terms = [(-1 if i % 2 == 0 else 1) * i for i in range(2, len(nodes) + 2)]
    while len(terms) > 1:
        groups = []
        for i in range(0, len(terms) - 1, 2):
            nodes.append(sorted(terms[i : i + 2]))
            groups.append(len(nodes) + 1)
        terms = groups + (terms[-1:] if len(terms) % 2 else [])
    return fixed(f"qualify{samples}", samples - 1, 0, samples, nodes, terms[0], "structural")


def parity(samples=5):
    nodes = [f"data@{age}" for age in range(samples)]
    root = 2
    for literal in range(3, samples + 2):
        nodes.append(sorted([root, -literal]))
        nodes.append(sorted([-root, literal]))
        nodes.append([-len(nodes) - 1, -len(nodes)])
        root = -len(nodes) - 1
    return fixed(f"parity{samples}", samples - 1, 0, 1 << (samples - 1), nodes, root, "parity")


def cases():
    return [
        axil(),
        axil(4),
        fixed(
            "filter_rise",
            3,
            0,
            4,
            [
                "filter_i@0",
                "stored_value_q@0",
                "filter_i@1",
                "filter_i@2",
                "filter_i@3",
                [-3, 2],
                [4, 5],
                [7, 8],
                [6, 9],
            ],
            10,
        ),
        fixed("dispatch_toggle", 4, 4, 2, ["status@0", "status@1", [-3, 2], [-2, 3], [-5, -4]], -6),
        # Two consecutive valid transfers to the same one-bit bank.
        fixed(
            "bank_hazard",
            1,
            0,
            3,
            ["bank@0", "bank@1", "valid@0", "valid@1", [-3, 2], [-2, 3], [-7, -6], [4, 5], [8, 9]],
            10,
            "structural",
        ),
        # Accept 10101 on the final one, including overlaps such as 1010101.
        fixed(
            "sync10101",
            4,
            0,
            5,
            [
                "serial@0",
                "serial@1",
                "serial@2",
                "serial@3",
                "serial@4",
                [-3, 2],
                [-5, 4],
                [7, 8],
                [6, 9],
            ],
            10,
            "structural",
        ),
        parity(),
        qualify(),
    ]
