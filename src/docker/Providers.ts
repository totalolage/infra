import * as Docker from "alchemy/Docker";
import * as Layer from "effect/Layer";

import { ComposeProjectProvider } from "./ComposeProject.ts";
import { ManagedDirectoryProvider } from "./ManagedDirectory.ts";

export const providers = () =>
  Layer.mergeAll(
    ComposeProjectProvider(),
    ManagedDirectoryProvider(),
  ).pipe(Layer.provideMerge(Docker.providers()));
