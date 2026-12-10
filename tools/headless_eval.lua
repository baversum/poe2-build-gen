-- headless_eval.lua — evaluate a PoB2 build XML headless, emit stats as one JSON line.
-- Usage (from <pob2>/src):
--   luajit tools/headless_eval.lua <ignored> <build.xml>     # single eval, JSON on stdout
--   POB_BUILD_XML=build.xml luajit tools/headless_eval.lua    # path via env var
--   luajit tools/headless_eval.lua --daemon                   # persistent: read length-prefixed
--                                                             # XML blocks on stdin, answer JSON lines
-- NOTE: PoB2's Main.lua consumes arg[1] as a potential import link (sets it to nil),
-- so the XML path must come from arg[2] or POB_BUILD_XML.

local dkjson = require("dkjson")

local mode = arg[1]
local function xmlPath()
  return os.getenv("POB_BUILD_XML") or arg[2] or arg[1]
end

local function collectStats()
  local stats = {}
  if build.calcsTab and build.calcsTab.mainOutput then
    for k, v in pairs(build.calcsTab.mainOutput) do
      if type(v) == "number" then stats[k] = v end
    end
  end
  if build.output then
    for k, v in pairs(build.output) do
      if type(v) == "number" and stats[k] == nil then stats[k] = v end
    end
  end
  return stats
end

local realPrint = print
local function silenced(fn, ...)
  print = function() end
  local ok, err = pcall(fn, ...)
  print = realPrint
  if not ok then error(err, 0) end
end

local function evalXml(xml)
  local t0 = os.clock()
  silenced(loadBuildFromXML, xml)
  silenced(runCallback, "OnFrame")
  local t1 = os.clock()
  local stats = collectStats()
  stats.__eval_cpu_s = t1 - t0
  return dkjson.encode(stats)
end

silenced(dofile, "HeadlessWrapper.lua")

if mode == "--daemon" then
  -- Persistent process: stdin carries "<byteCount>\n<xml bytes>", stdout answers "<json>\n".
  -- One PoB2 startup, many evals: this is what makes per-run cost measurable (< 100 ms target).
  while true do
    local lenLine = io.read("*l")
    if not lenLine then break end
    local n = tonumber(lenLine)
    if not n then break end
    local xml = io.read(n)
    if not xml or #xml < n then break end
    io.read("*l") -- trailing newline after the block
    local ok, res = pcall(evalXml, xml)
    if ok then
      io.write(res, "\n")
    else
      io.write(dkjson.encode({ __error = tostring(res) }), "\n")
    end
    io.flush()
  end
else
  local path = xmlPath()
  local f = assert(io.open(path, "r"))
  local xml = f:read("*a")
  f:close()
  io.write(evalXml(xml), "\n")
end
