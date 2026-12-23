// bun test preload (see bunfig.toml). Next's server runtime puts
// AsyncLocalStorage on globalThis before any request API loads; without it
// cookies()/headers() can never see a request store in tests. A test that opens
// no request scope (testRequest.ts) gets one without cookies, so pages render
// in English.
import { AsyncLocalStorage } from "node:async_hooks";

(globalThis as { AsyncLocalStorage?: unknown }).AsyncLocalStorage = AsyncLocalStorage;

// "server-only" is a build-time marker Next resolves; bun cannot. An empty
// stand-in lets tests import server modules (the root layout) the way Next does.
// require, not import: this file is typechecked with the app, which has no
// bun:test types.
const { mock } = require("bun:test") as { mock: { module(name: string, factory: () => object): void } };
mock.module("server-only", () => ({}));

const { workAsyncStorage } = require("next/dist/server/app-render/work-async-storage.external");
const { workUnitAsyncStorage } = require("next/dist/server/app-render/work-unit-async-storage.external");
const { RequestCookies } = require("next/dist/server/web/spec-extension/cookies");
const headers = new Headers();
const defaults = [
  [workAsyncStorage, { route: "/test" }],
  [workUnitAsyncStorage, { type: "request", phase: "render", cookies: new RequestCookies(headers), headers }],
] as const;
for (const [storage, fallback] of defaults) {
  const getStore = storage.getStore.bind(storage);
  storage.getStore = () => getStore() ?? fallback;
}
