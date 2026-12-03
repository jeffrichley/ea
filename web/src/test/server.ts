import { setupServer } from "msw/node";

// The daemon's API, faked at the network (handbook testing.md). A test adds the
// handlers it is about with `server.use(...)`; they reset after each test.
export const server = setupServer();
