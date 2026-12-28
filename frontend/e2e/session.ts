import { readFileSync } from "node:fs";

/** Written by `rhyftwalker token` and `rhyftwalker link` when the test stack starts. */
const secret = (name: string) => readFileSync(`${process.env.E2E_ACCESS_DIR ?? "/access"}/${name}`, "utf8").trim();

export const token = secret("token");
export const signInLink = () => /http\S+/.exec(secret("link"))![0];

export const signedIn = {
  cookies: [],
  origins: [{ origin: "http://localhost:4173", localStorage: [{ name: "rhyftwalker.session", value: token }] }],
};
export const signedOut = { cookies: [], origins: [] };
