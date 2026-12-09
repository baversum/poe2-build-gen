-- headless_eval.lua — evaluate a PoB2 build XML headless and print stats as key=value lines.
-- Usage: cd <pob2>/src && luajit <repo>/tools/headless_eval.lua /path/to/build.xml
dofile("HeadlessWrapper.lua")

local path = arg[1]
local f = assert(io.open(path, "r"))
local xml = f:read("*a")
f:close()

loadBuildFromXML(xml)
runCallback("OnFrame")

local function dump(tbl, label)
  if type(tbl) ~= "table" then return end
  local keys = {}
  for k in pairs(tbl) do keys[#keys + 1] = k end
  table.sort(keys, function(a, b) return tostring(a) < tostring(b) end)
  for _, k in ipairs(keys) do
    local v = tbl[k]
    if type(v) == "number" then
      print(string.format("%s.%s=%.6g", label, tostring(k), v))
    end
  end
end

print("== build.output ==")
dump(build.output, "output")
print("== calcsTab.mainOutput ==")
if build.calcsTab and build.calcsTab.mainOutput then dump(build.calcsTab.mainOutput, "main") end
print("DONE")
