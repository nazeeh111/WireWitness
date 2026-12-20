"""nextpnr-ice40 hooks to place paired endpoints and audit the routed cut."""

import json
import random


def check(ok, why):
    if not ok:
        raise RuntimeError(why)


def sides(ctx):
    result = {}
    for name, cell in ctx.cells:
        if cell.type != "ICESTORM_LC" or name in ("$PACKER_GND", "$PACKER_VCC"):
            continue
        if name.startswith(("x_SB_DFF", "msg_SB_DFF", "tx.")):
            result[name] = "west"
        elif name.startswith(("y_SB_DFF", "events_SB_DFF", "rx.")):
            result[name] = "east"
        else:
            raise RuntimeError(f"Unexpected packed cell {name}")
    return result


def sites(ctx, seed):
    # Sort the launch/capture registers by external bit first, so the same sample
    # has exactly the same endpoints across all implementations of each contract.
    def order(name):
        cell = ctx.cells[name]
        if not cell.ports["CLK"].net:
            return 1, name
        if name.startswith(("rx.", "events_SB_DFF")):
            return 0, cell.ports["O"].net.name
        return 0, cell.ports["I0"].net.name

    loc = {}
    rng = random.Random(seed)
    side = sides(ctx)
    for label, x0 in (("west", 6), ("east", 26)):
        slots = [f"X{x}/Y{y}/lc{z}" for x in (x0, x0 + 1) for y in (15, 16) for z in range(8)]
        rng.shuffle(slots)
        names = sorted((k for k, v in side.items() if v == label), key=order)
        check(len(names) <= len(slots), "Floorplan too small")
        loc.update(zip(names, slots[: len(names)], strict=True))
    return loc


def separate(ctx, seed):
    for name, bel in sites(ctx, seed).items():
        ctx.cells[name].setAttr("BEL", bel)


def measure(ctx, width, split, seed):
    if split:
        for name, bel in sites(ctx, seed).items():
            check(ctx.cells[name].bel == bel, f"Unexpected site for {name}")
    side = sides(ctx)
    want = {ctx.getNetByAlias("msg" if width == 1 else f"msg[{i}]").name for i in range(width)}
    actual, delays, spans = set(), [], []
    bus_pips = data_pips = 0
    for name, net in ctx.nets:
        if not net.driver.cell or net.driver.cell.name not in side:
            continue
        src = net.driver.cell
        sinks = [u for u in net.users if u.cell.name in side]
        if not sinks:
            continue
        pips = sum(1 for _, wire in net.wires if wire.pip is not None)
        data_pips += pips
        crossing = [u for u in sinks if side[src.name] != side[u.cell.name]]
        if crossing:
            check(side[src.name] == "west" and pips, "Unexpected reverse or unrouted crossing")
            bus_pips += pips
            actual.add(name)
            for u in crossing:
                spans.append(ctx.getBelLocation(u.cell.bel).x - ctx.getBelLocation(src.bel).x)
                delays.append(ctx.getDelayNS(ctx.getNetinfoRouteDelay(net, u)))
    check(actual == want and len(want) == width, f"Wrong cut {actual}, expected {want}")
    with open("bus.json", "w") as f:
        json.dump(
            {
                "nets": sorted(actual),
                "pips": bus_pips,
                "all_pips": data_pips,
                "max_ns": round(max(delays), 3),
                "min_dx": min(spans),
            },
            f,
        )
