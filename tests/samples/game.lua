local util = require("lib.util")
local M = {}

-- Starts the game.
function M.start(level)
  M.load(level)
  util.log(level)
end

function M:stop() helper() end

local function helper() end

M.load = function(level) helper() end

return M
