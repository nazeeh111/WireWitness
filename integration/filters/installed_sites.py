# Used by nextpnr before placement and after routing. All seven endpoint
# registers must sit at the same sites, including when packed with LUTs.
def constrain(ctx, placed):
    sites = {}
    for group, x, direction in [
        (("rst_n", "raw", "enable"), 6, "D_IN_0"),
        (("value", "ready", "alarm", "seen"), 26, "D_OUT_0"),
    ]:
        for slot, pin in enumerate(group):
            io = ctx.cells[pin + "$sb_io"]
            line = io.ports[direction].net
            if direction == "D_IN_0":
                (sink,) = list(line.users)
                cell = sink.cell
            else:
                cell = line.driver.cell
            site = f"X{x}/Y16/lc{slot}"
            if cell.type != "ICESTORM_LC" or not cell.ports["CLK"].net or cell.name in sites:
                raise ValueError(f"Invalid endpoint {pin} at {cell.name}")
            sites[cell.name] = site
            if not placed:
                cell.setAttr("BEL", site)
            elif cell.bel != site:
                raise ValueError(f"Changed endpoint {pin} from {site} to {cell.bel}")
    print("Fixed seven endpoints")
