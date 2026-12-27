-- Order matches the GUI. Offsets follow the io44 USB PCM channel order.
local ports = {
  {"main", "Headphones / Main", 0, 2},
  {"virtual_a", "Virtual Output A", 2, 2},
  {"virtual_b", "Virtual Output B", 4, 2},
  {"mic", "Mic 1", 0, 1},
  {"headset", "Headset Mic", 1, 1},
  {"line", "Line In", 2, 2},
  {"mix_a", "Stream Mix A", 4, 2},
  {"mix_b", "Stream Mix B", 6, 2},
}

local state = State("revelator")
local function valid(bits)
  return type(bits) == "string" and #bits == #ports and bits:match("^[01]+$")
end
local selected = state:load().ports
if not valid(selected) then selected = "10010000" end

local function create(target, index, port)
  local output = index <= 3
  local id, label, offset, count = table.unpack(port)
  local name = "revelator." .. id .. "." .. target
  local positions = {"AUX" .. offset}
  if count == 2 then positions[2] = "AUX" .. (offset + 1) end
  local public = Json.Object {
    ["node.name"] = name,
    ["node.description"] = "Revelator io44 · " .. label,
    ["media.class"] = output and "Audio/Sink" or "Audio/Source",
    ["audio.position"] = count == 1 and "[ MONO ]" or "[ FL FR ]",
    ["device.vendor.id"] = "0x194f",
    ["device.product.id"] = "0x0424",
  }
  local internal = Json.Object {
    ["node.name"] = name .. ".split",
    ["media.class"] = output and "Stream/Output/Audio/Internal" or "Stream/Input/Audio/Internal",
    ["target.object"] = target,
    ["audio.position"] = Json.Array(positions),
    ["stream.dont-remix"] = true,
    ["node.passive"] = true,
    ["node.dont-fallback"] = true,
    ["state.restore-props"] = false,
  }
  local args = Json.Object {
    ["capture.props"] = output and public or internal,
    ["playback.props"] = output and internal or public,
  }
  return LocalModule("libpipewire-module-loopback", args:get_data(), {})
end

local parents = {}
local function update()
  for target, parent in pairs(parents) do
    for i, port in ipairs(ports) do
      if (i <= 3) == parent.output and selected:sub(i,i) == "1" then
        parent.modules[i] = parent.modules[i] or create(target, i, port)
      else
        parent.modules[i] = nil
      end
    end
  end
end

nodes = ObjectManager {
  Interest { type = "node", Constraint { "revelator.direction", "+", type = "pw" } }
}
nodes:connect("object-added", function(_, node)
  parents[node.properties["node.name"]] = {
    output = node.properties["revelator.direction"] == "playback", modules = {}
  }
  update()
end)
nodes:connect("object-removed", function(_, node)
  parents[node.properties["node.name"]] = nil
  update()
end)
nodes:activate()

metadata = ImplMetadata("revelator")
metadata:activate(Features.ALL, function(m, err)
  if err then Log.warning(tostring(err)) return end
  m:set(0, "ports", "Spa:String", selected)
  m:connect("changed", function(_, subject, key, kind, value)
    if subject == 0 and key == "ports" and valid(value) and value ~= selected then
      selected = value
      state:save_after_timeout({ports = selected})
      update()
    end
  end)
end)
