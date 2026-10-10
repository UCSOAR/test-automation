"""Custom host hooks (hooks: [hil/my_hooks.py] in soartest.yaml)."""
from soartest.hooks import hook


@hook("radio.tx")
def ground_station_hears_it(ctx):
    # e.g. open the ground-station radio over serial before the board transmits
    result = yield
    # ctx.require(gs.wait_for(bytes.fromhex(ctx.args["data"])), "ground station heard nothing")
