import * as Alchemy from "alchemy";
import * as Effect from "effect/Effect";

import { providers } from "./src/docker/Providers.ts";
import { Vps2 } from "./src/vps2/Vps2.ts";

export default Alchemy.Stack(
  "InfraVps2",
  {
    providers: providers(),
    state: Alchemy.localState(),
  },
  Effect.gen(function* () {
    return yield* Vps2;
  }),
);
