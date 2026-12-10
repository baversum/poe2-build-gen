-- dump_data.lua — run inside PoB2 headless, dumps game data as JSON files.
-- Usage (from <pob2>/src):
--   luajit tools/dump_data.lua <outdir>
-- Produces: <outdir>/gems.json  <outdir>/tree.json  <outdir>/classes.json
local dkjson = require("dkjson")
local outdir = arg[2] or arg[1] or "/tmp/pob2-data"
os.execute("mkdir -p " .. outdir)

local realPrint = print
print = function() end
dofile("HeadlessWrapper.lua")

-- serialize only scalars + flat arrays of scalars, depth-limited, cycle-safe
local function ser(v, depth)
  local tv = type(v)
  if tv == "number" or tv == "string" or tv == "boolean" then return v end
  if tv ~= "table" or depth <= 0 then return nil end
  if next(v) == nil then return {} end
  local isArr = (#v > 0)
  local out = {}
  if isArr then
    for i, vv in ipairs(v) do
      local s = ser(vv, depth - 1)
      if s ~= nil then out[i] = s end
    end
    if #out == 0 then return nil end
    return out
  else
    for k, vv in pairs(v) do
      local s = ser(vv, depth - 1)
      if s ~= nil and type(k) == "string" then out[k] = s end
    end
    if next(out) == nil then return nil end
    return out
  end
end

local function writeJson(name, obj)
  local f = assert(io.open(outdir .. "/" .. name, "w"))
  f:write(dkjson.encode(obj, { indent = false }))
  f:close()
  print = realPrint
  print("wrote " .. outdir .. "/" .. name)
  print = function() end
end

-- GEMS: keep the useful subset of fields per gem
local gemFields = {
  "name", "displayName", "type", "tags", "grantedEffectLevel",
  "requiredLevel", "requiredStrength", "requiredDexterity", "requiredIntelligence",
  "weaponTypes", "baseFlags", "color", "skillTypes", "support", "skillGemType",
  "manaCost", "cooldown", "castTime", "critChance", "baseDamage Effectiveness",
}
local gems = {}
local n = 0
for id, g in pairs(data.gems) do
  local rec = { id = id }
  for k, v in pairs(g) do
    if type(v) == "string" or type(v) == "number" or type(v) == "boolean" then
      rec[k] = v
    elseif type(v) == "table" then
      local flat = ser(v, 3)
      if flat then rec[k] = flat end
    end
  end
  -- fields the build XML needs: gemId = key, skillId = grantedEffect.id
  if type(g.grantedEffect) == "table" then
    rec.skillId = g.grantedEffect.id
    rec.grantedEffectName = g.grantedEffect.name
    rec.isSupport = type(g.grantedEffect.id) == "string" and g.grantedEffect.id:find("^Support") ~= nil
    -- skill type ids (SkillType enum) for support-compatibility matching
    if type(g.grantedEffect.skillTypes) == "table" then
      local ids = {}
      for id in pairs(g.grantedEffect.skillTypes) do ids[#ids + 1] = id end
      table.sort(ids)
      rec.skillTypeIds = ids
    end
    if type(g.grantedEffect.requireSkillTypes) == "table" then
      local ids = {}
      for id in pairs(g.grantedEffect.requireSkillTypes) do ids[#ids + 1] = id end
      table.sort(ids)
      rec.requireSkillTypes = ids
    end
    if type(g.grantedEffect.excludeSkillTypes) == "table" then
      local ids = {}
      for id in pairs(g.grantedEffect.excludeSkillTypes) do ids[#ids + 1] = id end
      table.sort(ids)
      rec.excludeSkillTypes = ids
    end
  end
  gems[#gems + 1] = rec
  n = n + 1
end
table.sort(gems, function(a, b) return (a.name or "") < (b.name or "") end)
writeJson("gems.json", { count = n, gems = gems })

-- TREE: nodes with stats, mods, position, connections (from build.spec.tree)
local tree = build.spec.tree
local keepNodeKeys = {
  id = true, dn = true, name = true, type = true, icon = true,
  x = true, y = true, orbit = true, orbitIndex = true, rsq = true, size = true,
  isJewelSocket = true, isNotable = true, isKeystone = true,
  stats = true, sd = true, connections = true, linkedId = true, group = true,
  modKey = true, ascendancyName = true, skill = true, g = true,
}
local function serNode(node)
  local rec = {}
  for k, v in pairs(node) do
    if keepNodeKeys[k] then
      local s = ser(v, 3)
      if s ~= nil then rec[k] = s end
    end
  end
  -- connections: keep only target ids
  if type(node.connections) == "table" then
    local ids = {}
    for _, c in ipairs(node.connections) do
      if type(c) == "table" and c.id then ids[#ids + 1] = c.id end
    end
    rec.connections = ids
  end
  if type(node.linkedId) == "table" then rec.linkedId = node.linkedId end
  return rec
end
local nodes = {}
local ncount = 0
for id, node in pairs(tree.nodes) do
  local rec = serNode(node)
  rec.id = tonumber(id) or id
  nodes[#nodes + 1] = rec
  ncount = ncount + 1
end
table.sort(nodes, function(a, b) return tostring(a.id) < tostring(b.id) end)
writeJson("tree.json", { treeVersion = tostring(tree.treeVersion),
                         nodeCount = ncount, nodes = nodes })

-- CLASSES + ascendancies (with the integer ids used in build XML)
local classes = {}
for _, c in pairs(tree.classes or {}) do
  local asc = {}
  for _, a in pairs(c.ascendancies or {}) do
    asc[#asc + 1] = { name = a.name, internalId = a.id or a.ascendancyId }
  end
  classes[#classes + 1] = {
    name = c.name,
    integerId = tree.classNameMap and tree.classNameMap[c.name] or nil,
    startNodeId = c.startNodeId,
    ascendancies = asc,
  }
end
table.sort(classes, function(a, b) return (a.name or "") < (b.name or "") end)
writeJson("classes.json", classes)

-- ITEM BASES (data.itemBases): keep equippable bases with low level req
local keepTypes = {
  Staff = true, Wand = true, Sceptre = true, Axe = true, Sword = true, Mace = true,
  Bow = true, Claw = true, Dagger = true, Crossbow = true, Spear = true, Flail = true,
  ["Body Armour"] = true, Helmet = true, Gloves = true, Boots = true, Belt = true,
  Ring = true, Amulet = true, Shield = true, Quiver = true, Charm = true,
}
local bases = {}
local nb = 0
for id, b in pairs(data.itemBases or {}) do
  if b.name and keepTypes[b.type] then
    local lvl = type(b.req) == "table" and (b.req.level or 0) or 0
    if lvl <= 70 then
      bases[#bases + 1] = {
        id = id, name = b.name, type = b.type,
        tags = ser(b.tags, 1), implicit = b.implicit,
        req = ser(b.req, 1), socketLimit = b.socketLimit, quality = b.quality,
      }
      nb = nb + 1
    end
  end
end
table.sort(bases, function(a, b) return (a.name or "") < (b.name or "") end)
writeJson("bases.json", { count = nb, bases = bases })

-- SkillType enum: id -> name (for requireSkillTypes matching)
local skilltypes = {}
for name, id in pairs(SkillType or {}) do
  skilltypes[tostring(id)] = name
end
writeJson("skilltypes.json", skilltypes)

print = realPrint
print("DONE dump_data")
