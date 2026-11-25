-- First Assist: how does Resolve's "Good Take" tag accept a value from a script? (v1.14)
-- Select ONE clip in the Media Pool, run Workspace > Scripts > First Assist - Good Take Test.
-- Tries each likely way of setting it, reads it back, and puts the clip's own value back at the end.
-- Results appear as a bin called "FA Good Take Test <time>" with one sub-folder per result. Delete it afterwards.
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

  -- 1. which existing fields mention take, tag or flag
  local okM, all = pcall(function() return clip:GetMetadata() end)
  if okM and type(all) == "table" then
    for k, v in pairs(all) do local l = string.lower(k)
      if l:find("take") or l:find("tag") or l:find("flag") then note("3 META " .. k .. " = " .. tostring(v)) end end
  end
  local okP, props = pcall(function() return clip:GetClipProperty() end)
  if okP and type(props) == "table" then
    for k, v in pairs(props) do local l = string.lower(k)
      if l:find("take") or l:find("tag") or l:find("flag") then note("3 PROP " .. k .. " = " .. tostring(v)) end end
  end

  -- 2. try to set it
  local keys = {"Good Take", "Tag", "Take"}
  local before = {}
  for _, k in ipairs(keys) do local o, v = pcall(function() return clip:GetMetadata(k) end); before[k] = (o and v) or "" end
  local tests = {{"Good Take", "Good Take"}, {"Good Take", "1"}, {"Good Take", "true"}, {"Good Take", "Yes"},
                 {"Tag", "Good Take"}, {"Take", "Good Take"}}
  local good, bad = 0, 0
  for i, t in ipairs(tests) do
    local okW, r = pcall(function() return clip:SetMetadata(t[1], t[2]) end)
    local okR, back = pcall(function() return clip:GetMetadata(t[1]) end)
    local n = string.format("%02d", i)
    if okW and r and okR and back and back ~= "" then good = good + 1
      note("1 YES " .. n .. " " .. t[1] .. " = " .. t[2] .. " (reads back " .. tostring(back) .. ")")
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
  local rep = mp:AddSubFolder(root, "FA Good Take Test " .. (okD and stamp or tostring(#root:GetSubFolderList() + 1)))
  for _, s in ipairs(results) do mp:AddSubFolder(rep, (s:gsub("[/:\\]", "-")):sub(1, 120)) end
  mp:SetCurrentFolder(back)
end)
