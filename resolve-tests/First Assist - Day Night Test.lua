-- First Assist: does Resolve accept Notion's Day / Night and Environment values? (v1.14)
-- Select ONE clip in the Media Pool, run Workspace > Scripts > First Assist - Day Night Test.
-- Each value is written, read back, and the clip's own values are put back at the end.
-- Results appear as a bin called "FA Day Night Test <time>" with one sub-folder per result
-- (Console output doesn't show in free Resolve). Delete that bin afterwards.
local R = resolve or (Resolve and Resolve()) or (app and app:GetResolve())
local results = {}
local function note(s) table.insert(results, s) end

local ok, err = pcall(function()
  local pm = R:GetProjectManager()
  local proj = pm:GetCurrentProject()
  local mp = proj:GetMediaPool()
  local clip, how
  local okSel, sel = pcall(function() return mp:GetSelectedClips() end)
  if okSel and sel then for _, c in pairs(sel) do clip = c; how = "selected" break end end
  if not clip then
    local cl = mp:GetCurrentFolder():GetClipList()
    if cl then for _, c in pairs(cl) do clip = c; how = "first in bin" break end end
  end
  if not clip then note("0 No clip found - select a clip first") return end
  note("0 Clip (" .. how .. ") " .. tostring(clip:GetName()))

  local fields = {"Day / Night", "Environment"}
  local before = {}
  for _, f in ipairs(fields) do
    local okR, v = pcall(function() return clip:GetMetadata(f) end)
    before[f] = (okR and v) or ""
  end

  local tests = {
    {"Day / Night", "MORNING"}, {"Day / Night", "MIDDAY"}, {"Day / Night", "AFTERNOON"},
    {"Day / Night", "EVENING"}, {"Day / Night", "NIGHT"}, {"Day / Night", "UNKNOWN"},
    {"Environment", "INT."}, {"Environment", "EXT."},
  }
  local good, bad = 0, 0
  for i, t in ipairs(tests) do
    local okW, r = pcall(function() return clip:SetMetadata(t[1], t[2]) end)
    local okR, back = pcall(function() return clip:GetMetadata(t[1]) end)
    local n = string.format("%02d", i)
    if okW and r and back == t[2] then good = good + 1; note("1 YES " .. n .. " " .. t[1] .. " = " .. t[2])
    else bad = bad + 1; note("2 NO " .. n .. " " .. t[1] .. " = " .. t[2] .. " (set " .. tostring(okW and r) .. ", read " .. tostring(okR and back) .. ")") end
  end

  for _, f in ipairs(fields) do  -- put the clip's own values back
    pcall(function() clip:SetMetadata(f, before[f]) end)
  end
  note("0 Summary " .. good .. " worked, " .. bad .. " failed. Clip values restored.")
  pm:SaveProject()
end)
if not ok then note("9 SCRIPT ERROR " .. tostring(err)) end

pcall(function()
  local mp = R:GetProjectManager():GetCurrentProject():GetMediaPool()
  local root = mp:GetRootFolder()
  local back = mp:GetCurrentFolder()
  local okD, stamp = pcall(function() return os.date("%H.%M.%S") end)
  local rep = mp:AddSubFolder(root, "FA Day Night Test " .. (okD and stamp or tostring(#root:GetSubFolderList() + 1)))
  for _, s in ipairs(results) do
    mp:AddSubFolder(rep, (s:gsub("[/:\\]", "-")):sub(1, 120))
  end
  mp:SetCurrentFolder(back)
end)
