const router = require("./router");

/** Starts the server. */
function listen(port) { return router.handle(port); }
exports.create = function create() { return listen(1); };
app.handle = function handle(req) { create(); };
class Queue { push(x) { this.flush(); } flush() {} }
module.exports = { listen };
