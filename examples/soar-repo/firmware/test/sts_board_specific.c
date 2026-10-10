/* A board-specific test that lives in the SOAR repo, not the submodule.
 * Drop the file in, rebuild the test firmware: the host picks it up
 * automatically on the next `soartest run` — nothing else to edit. */
#include "sts.h"
#include "pyro.h"

STS_TEST(pyro_continuity, "pyro.continuity",
         "channel:u32=0",
         "ohms in [0.5,5.0]",                 /* e-match bridge wire */
         200, STS_F_MANUAL, "Measure e-match continuity on a pyro channel (no firing)")
{
    float ohms;
    STS_CHECK_OK(pyro_measure_continuity(sts_arg_u32(ctx, "channel"), &ohms));
    sts_val_f32(ctx, "ohms", ohms);
    return STS_PASS;
}
