-- First Assist: which camera fields accept values from a script? (v1.14)
-- Select ONE clip in the Media Pool, run Workspace > Scripts > First Assist - Camera Fields Test.
-- Writes each camera field, reads it back, and puts the clip's own value back straight after.
-- Results appear as a bin called "FA Camera Test <time>" with one sub-folder per result. Delete it afterwards.
local R = resolve or (Resolve and Resolve()) or (app and app:GetResolve())
local results = {}
local function note(s) table.insert(results, s) end

local ok, err = pcall(function()
  local pm = R:GetProjectManager()
  local mp = pm:GetCurrentProject():GetMediaPool()
  local clip, how
  local function isClip(x)
    if type(x) ~= "userdata" and type(x) ~= "table" then return false end
    local o, n = pcall(function() return x:GetName() end)
    return o and n ~= nil
  end
  local okSel, sel = pcall(function() return mp:GetSelectedClips() end)
  if okSel and type(sel) == "table" then
    for k, v in pairs(sel) do
      if isClip(v) then clip = v; how = "selected" break end
      if isClip(k) then clip = k; how = "selected" break end
    end
  elseif okSel and isClip(sel) then clip = sel; how = "selected" end
  if not clip then
    local cl = mp:GetCurrentFolder():GetClipList()
    if cl then for _, c in pairs(cl) do if isClip(c) then clip = c; how = "first in bin" break end end end
  end
  if not clip then note("0 No clip found - select a clip first") return end
  note("0 Clip (" .. how .. ") " .. tostring(clip:GetName()))

  local tests = {
    {"Camera Manufacturer", "Sony"}, {"Camera Type", "A7R II"}, {"Camera Serial #", "TEST123"},
    {"Lens Type", "FE 24-70mm F4"}, {"Lens Notes", "test lens note"}, {"Focal Point (mm)", "35"},
    {"ISO", "800"}, {"Camera Aperture", "f/11"}, {"Camera Aperture", "11"},
    {"Shutter", "1/125"}, {"Shutter", "72"}, {"Shutter Angle", "72"}, {"Shutter Speed", "1/125"},
    {"White Point (Kelvin)", "5600"}, {"Camera FPS", "25"}, {"Camera Notes", "test camera note"},
  }
  local before = {}
  for _, t in ipairs(tests) do if before[t[1]] == nil then
    local o, v = pcall(function() return clip:GetMetadata(t[1]) end); before[t[1]] = (o and v) or "" end end
  local good, bad = 0, 0
  for i, t in ipairs(tests) do
    local okW, r = pcall(function() return clip:SetMetadata(t[1], t[2]) end)
    local okR, back = pcall(function() return clip:GetMetadata(t[1]) end)
    local n = string.format("%02d", i)
    if okW and r and okR and back == t[2] then good = good + 1; note("1 YES " .. n .. " " .. t[1] .. " = " .. t[2])
    else bad = bad + 1
      note("2 NO " .. n .. " " .. t[1] .. " = " .. t[2] .. " (set " .. tostring(okW and r) .. ", read " .. tostring(okR and back) .. ")") end
    pcall(function() clip:SetMetadata(t[1], before[t[1]]) end)
  end
  note("0 Summary " .. good .. " worked, " .. bad .. " failed. Clip values restored.")
  pm:SaveProject()
end)
if not ok then note("9 SCRIPT ERROR " .. tostring(err)) end

pcall(function()
  local mp = R:GetProjectManager():GetCurrentProject():GetMediaPool()
  local root, back = mp:GetRootFolder(), mp:GetCurrentFolder()
  local okD, stamp = pcall(function() return os.date("%H.%M.%S") end)
  local rep = mp:AddSubFolder(root, "FA Camera Test " .. (okD and stamp or tostring(#root:GetSubFolderList() + 1)))
  for _, s in ipairs(results) do mp:AddSubFolder(rep, (s:gsub("[/:\\]", "-")):sub(1, 120)) end
  mp:SetCurrentFolder(back)
end)
