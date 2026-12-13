import * as Effect from "effect/Effect";

import { Vps2Host } from "./Host.ts";
import { Pangolin } from "./Pangolin.ts";
import { Watchtower } from "./Watchtower.ts";

/** The VPS is one independently deployable Alchemy stack and state boundary. */
export const Vps2 = Effect.gen(function* () {
  const pangolin = yield* Pangolin;
  const watchtower = yield* Watchtower;

  return { dockerContext: Vps2Host.dockerContext, pangolin, watchtower };
});
