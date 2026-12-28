-- Super+D tap: toggle maximize (or restore hidden windows if in 2-window split-maximize mode)
-- Super+D hold: enter selection mode with thick green outline on source window,
--   arrow keys select a second window on the same monitor (both highlighted thick green),
--   releasing Super or D places the two windows side-by-side maximized (hiding others temporarily).

local HOLD_MS = 220
local POLL_MS = 40
local PICK_TAG = "split_pick"
local SUBMAP_NAME = "split_pick"

-- Thick green outline for both active and inactive windows tagged with split_pick
hl.window_rule({
    match        = { tag = PICK_TAG },
    border_size  = 4,
    border_color = "rgba(00e676ff) rgba(00e676ff)",
})

-- Persistent state across key events
local state = {
    press_id       = 0,
    d_down         = false,
    selecting      = false,
    ws_id          = nil,
    ws_name        = nil,
    src_addr       = nil,
    target_addr    = nil,
    split_sessions = {}, -- [ws_id] = { ws_name = ..., hidden = { addr1, addr2, ... } }
}

local function safe_field(obj, field)
    local ok, val = pcall(function() return obj[field] end)
    if ok then return val end
    return nil
end

local function is_pinned(win)
    local p = safe_field(win, "pinned")
    return p == true or p == 1
end

local function is_selectable(win)
    if not win then return false end
    if not safe_field(win, "mapped") then return false end
    if safe_field(win, "hidden") then return false end
    if is_pinned(win) then return false end
    return true
end

local function tag_win(addr, add)
    if not addr then return end
    local w = hl.get_window("address:" .. addr)
    if not w then return end
    local prefix = add and "+" or "-"
    hl.dispatch(hl.dsp.window.tag({ tag = prefix .. PICK_TAG, window = "address:" .. addr }))
end

local function clear_all_pick_tags()
    local wins = hl.get_windows()
    if not wins then return end
    for _, w in ipairs(wins) do
        local tags = safe_field(w, "tags")
        if type(tags) == "table" then
            for _, t in ipairs(tags) do
                if t == PICK_TAG then
                    hl.dispatch(hl.dsp.window.tag({ tag = "-" .. PICK_TAG, window = "address:" .. w.address }))
                    break
                end
            end
        end
    end
end

local function win_center(w)
    local at = w.at
    local sz = w.size
    return at.x + sz.x / 2, at.y + sz.y / 2
end

local function get_ws_candidates(ws_id)
    local ws = hl.get_workspace(ws_id)
    if not ws then
        ws = hl.get_active_workspace()
    end
    if not ws then return {} end
    local wins = hl.get_workspace_windows(ws) or {}
    local out = {}
    for _, w in ipairs(wins) do
        if is_selectable(w) then
            out[#out + 1] = w
        end
    end
    return out
end

local function build_bsp(rects)
    if #rects == 1 then
        return { leaf = rects[1].addr }
    end

    -- Try vertical cut (left | right)
    local by_x = {}
    for i, r in ipairs(rects) do by_x[i] = r end
    table.sort(by_x, function(a, b)
        if a.x ~= b.x then return a.x < b.x end
        return a.y < b.y
    end)

    local max_r = -math.huge
    for i = 1, #by_x - 1 do
        local r_edge = by_x[i].x + by_x[i].w
        if r_edge > max_r then max_r = r_edge end

        local min_l = math.huge
        for j = i + 1, #by_x do
            if by_x[j].x < min_l then min_l = by_x[j].x end
        end

        if max_r <= min_l + 40 then
            local left, right = {}, {}
            for j = 1, i do left[#left + 1] = by_x[j] end
            for j = i + 1, #by_x do right[#right + 1] = by_x[j] end
            return { dir = "r", a = build_bsp(left), b = build_bsp(right) }
        end
    end

    -- Try horizontal cut (top / bottom)
    local by_y = {}
    for i, r in ipairs(rects) do by_y[i] = r end
    table.sort(by_y, function(a, b)
        if a.y ~= b.y then return a.y < b.y end
        return a.x < b.x
    end)

    local max_b = -math.huge
    for i = 1, #by_y - 1 do
        local b_edge = by_y[i].y + by_y[i].h
        if b_edge > max_b then max_b = b_edge end

        local min_t = math.huge
        for j = i + 1, #by_y do
            if by_y[j].y < min_t then min_t = by_y[j].y end
        end

        if max_b <= min_t + 40 then
            local top, bottom = {}, {}
            for j = 1, i do top[#top + 1] = by_y[j] end
            for j = i + 1, #by_y do bottom[#bottom + 1] = by_y[j] end
            return { dir = "d", a = build_bsp(top), b = build_bsp(bottom) }
        end
    end

    -- Fallback: split evenly by x
    local mid = math.floor(#by_x / 2)
    local left, right = {}, {}
    for j = 1, mid do left[#left + 1] = by_x[j] end
    for j = mid + 1, #by_x do right[#right + 1] = by_x[j] end
    return { dir = "r", a = build_bsp(left), b = build_bsp(right) }
end

local function first_leaf(node)
    if node.leaf then return node.leaf end
    return first_leaf(node.a)
end

local function collect_bsp_ops(node, ops)
    if node.leaf then return end
    ops[#ops + 1] = {
        anchor = first_leaf(node.a),
        target = first_leaf(node.b),
        dir    = node.dir,
    }
    collect_bsp_ops(node.a, ops)
    collect_bsp_ops(node.b, ops)
end

local function restore_split_session(ws_id, focus_addr)
    local session = state.split_sessions[ws_id]
    if not session then return false end

    local ws_name = session.ws_name
    local hide_ws = "special:split_hide_" .. tostring(ws_id)
    state.split_sessions[ws_id] = nil

    -- Filter tiled snapshot to windows that still exist
    local alive_tiled = {}
    local tiled_set = {}
    for _, r in ipairs(session.tiled_snapshot or {}) do
        if hl.get_window("address:" .. r.addr) then
            alive_tiled[#alive_tiled + 1] = r
            tiled_set[r.addr] = true
        end
    end

    local restored_any = false

    if #alive_tiled >= 2 then
        local tree = build_bsp(alive_tiled)
        local root_addr = first_leaf(tree)
        local ops = {}
        collect_bsp_ops(tree, ops)

        -- Move all tiled windows except root_addr into hide_ws temporarily
        for _, r in ipairs(alive_tiled) do
            if r.addr ~= root_addr then
                hl.dispatch(hl.dsp.window.move({
                    workspace = hide_ws,
                    silent    = true,
                    window    = "address:" .. r.addr,
                }))
            end
        end

        -- Ensure root_addr is on ws_name
        hl.dispatch(hl.dsp.window.move({
            workspace = ws_name,
            silent    = true,
            window    = "address:" .. root_addr,
        }))

        -- Re-insert every other window in exact BSP order using preselect
        for _, op in ipairs(ops) do
            hl.dispatch(hl.dsp.focus({ window = "address:" .. op.anchor }))
            hl.dispatch(hl.dsp.layout("preselect " .. op.dir))
            hl.dispatch(hl.dsp.window.move({
                workspace = ws_name,
                silent    = true,
                window    = "address:" .. op.target,
            }))
        end
        restored_any = true
    elseif #alive_tiled == 1 then
        hl.dispatch(hl.dsp.window.move({
            workspace = ws_name,
            silent    = true,
            window    = "address:" .. alive_tiled[1].addr,
        }))
        restored_any = true
    end

    -- Restore any remaining hidden windows (e.g. floating windows)
    for _, addr in ipairs(session.hidden or {}) do
        if not tiled_set[addr] and hl.get_window("address:" .. addr) then
            hl.dispatch(hl.dsp.window.move({
                workspace = ws_name,
                silent    = true,
                window    = "address:" .. addr,
            }))
            restored_any = true
        end
    end

    if focus_addr and hl.get_window("address:" .. focus_addr) then
        hl.dispatch(hl.dsp.focus({ window = "address:" .. focus_addr }))
    end

    return restored_any
end

local function handle_tap()
    local ws = hl.get_active_workspace()
    if ws and state.split_sessions[ws.id] then
        local active = hl.get_active_window()
        local active_addr = active and active.address or nil
        if restore_split_session(ws.id, active_addr) then
            return
        end
    end
    hl.dispatch(hl.dsp.window.fullscreen({ mode = "maximized", action = "toggle" }))
end

local function cancel_select_mode()
    if not state.selecting then return end
    state.selecting = false
    state.d_down = false
    state.press_id = state.press_id + 1

    hl.dispatch(hl.dsp.submap("reset"))
    tag_win(state.src_addr, false)
    tag_win(state.target_addr, false)
    clear_all_pick_tags()

    state.src_addr = nil
    state.target_addr = nil
    state.ws_id = nil
    state.ws_name = nil
end

local function enforce_side_by_side(left_addr, right_addr, focus_addr)
    -- Step 1: ensure horizontal split (not vertical stack)
    hl.timer(function()
        local lw = hl.get_window("address:" .. left_addr)
        local rw = hl.get_window("address:" .. right_addr)
        if not lw or not rw then return end

        local dx = math.abs(lw.at.x - rw.at.x)
        local dy = math.abs(lw.at.y - rw.at.y)
        if dy > 20 and dx < 20 then
            hl.dispatch(hl.dsp.focus({ window = "address:" .. left_addr }))
            hl.dispatch(hl.dsp.layout("togglesplit"))
        end

        -- Step 2: ensure left_addr is on the left and 50/50 split
        hl.timer(function()
            local lw2 = hl.get_window("address:" .. left_addr)
            local rw2 = hl.get_window("address:" .. right_addr)
            if not lw2 or not rw2 then return end

            if lw2.at.x > rw2.at.x then
                hl.dispatch(hl.dsp.focus({ window = "address:" .. left_addr }))
                hl.dispatch(hl.dsp.window.swap({ direction = "left" }))
            end

            if focus_addr and hl.get_window("address:" .. focus_addr) then
                hl.dispatch(hl.dsp.focus({ window = "address:" .. focus_addr }))
            end
        end, { timeout = 35, type = "oneshot" })
    end, { timeout = 45, type = "oneshot" })
end

local function finish_select_mode()
    if not state.selecting then return end

    local src_addr    = state.src_addr
    local target_addr = state.target_addr
    local ws_id       = state.ws_id
    local ws_name     = state.ws_name

    state.selecting   = false
    state.d_down      = false
    state.press_id    = state.press_id + 1
    state.src_addr    = nil
    state.target_addr = nil
    state.ws_id       = nil
    state.ws_name     = nil

    hl.dispatch(hl.dsp.submap("reset"))
    tag_win(src_addr, false)
    tag_win(target_addr, false)
    clear_all_pick_tags()

    if not src_addr or not target_addr or src_addr == target_addr then
        return
    end

    local w1 = hl.get_window("address:" .. src_addr)
    local w2 = hl.get_window("address:" .. target_addr)
    if not w1 or not w2 then return end

    -- Ordering rule:
    --   - If horizontally separated: left-most stays left, right-most stays right.
    --   - If vertically stacked in same column: top goes left, bottom goes right.
    local cx1, cy1 = win_center(w1)
    local cx2, cy2 = win_center(w2)
    local left_addr, right_addr
    if math.abs(cx1 - cx2) > 20 then
        if cx1 < cx2 then
            left_addr, right_addr = src_addr, target_addr
        else
            left_addr, right_addr = target_addr, src_addr
        end
    else
        if cy1 < cy2 then
            left_addr, right_addr = src_addr, target_addr
        else
            left_addr, right_addr = target_addr, src_addr
        end
    end

    -- Collect all other selectable windows on this workspace and hide them silently
    local candidates = get_ws_candidates(ws_id)
    local hide_ws = "special:split_hide_" .. tostring(ws_id)

    local existing = state.split_sessions[ws_id]
    local tiled_snapshot = existing and existing.tiled_snapshot or nil
    if not tiled_snapshot then
        tiled_snapshot = {}
        for _, w in ipairs(candidates) do
            if not w.floating then
                tiled_snapshot[#tiled_snapshot + 1] = {
                    addr = w.address,
                    x    = w.at.x,
                    y    = w.at.y,
                    w    = w.size.x,
                    h    = w.size.y,
                }
            end
        end
    end

    local hidden_list = {}
    local seen = {}
    if existing and existing.hidden then
        for _, a in ipairs(existing.hidden) do
            if a ~= left_addr and a ~= right_addr and not seen[a] then
                seen[a] = true
                hidden_list[#hidden_list + 1] = a
            end
        end
    end

    for _, w in ipairs(candidates) do
        local a = w.address
        if a ~= left_addr and a ~= right_addr then
            if not seen[a] then
                seen[a] = true
                hidden_list[#hidden_list + 1] = a
            end
            hl.dispatch(hl.dsp.window.move({
                workspace = hide_ws,
                silent    = true,
                window    = "address:" .. a,
            }))
        end
    end

    if #hidden_list > 0 then
        state.split_sessions[ws_id] = {
            ws_name        = ws_name,
            hidden         = hidden_list,
            tiled_snapshot = tiled_snapshot,
        }
    end

    -- Ensure both selected windows are tiled and not fullscreen/maximized
    for _, addr in ipairs({ left_addr, right_addr }) do
        local w = hl.get_window("address:" .. addr)
        if w then
            if w.fullscreen and w.fullscreen ~= 0 then
                hl.dispatch(hl.dsp.focus({ window = "address:" .. addr }))
                hl.dispatch(hl.dsp.window.fullscreen({ mode = "maximized", action = "unset" }))
            end
            if w.floating then
                hl.dispatch(hl.dsp.window.float({ action = "tile", window = "address:" .. addr }))
            end
        end
    end

    enforce_side_by_side(left_addr, right_addr, src_addr)
end

local function navigate(dir)
    if not state.selecting or not state.src_addr then return end

    local cur_addr = state.target_addr or state.src_addr
    local cur = hl.get_window("address:" .. cur_addr)
    if not cur then return end

    local cx, cy = win_center(cur)
    local candidates = get_ws_candidates(state.ws_id)

    local best_win = nil
    local best_score = math.huge

    for _, w in ipairs(candidates) do
        if w.address ~= cur_addr then
            local wx, wy = win_center(w)
            local dx = wx - cx
            local dy = wy - cy
            local primary, perp = nil, nil

            if dir == "left" and dx < -5 then
                primary, perp = -dx, math.abs(dy)
            elseif dir == "right" and dx > 5 then
                primary, perp = dx, math.abs(dy)
            elseif dir == "up" and dy < -5 then
                primary, perp = -dy, math.abs(dx)
            elseif dir == "down" and dy > 5 then
                primary, perp = dy, math.abs(dx)
            end

            if primary then
                local score = primary + perp * 2.5
                if score < best_score then
                    best_score = score
                    best_win = w
                end
            end
        end
    end

    if not best_win then return end

    if best_win.address == state.src_addr then
        -- Moved back onto the source window: clear second selection
        if state.target_addr and state.target_addr ~= state.src_addr then
            tag_win(state.target_addr, false)
        end
        state.target_addr = nil
    else
        if state.target_addr and state.target_addr ~= state.src_addr then
            tag_win(state.target_addr, false)
        end
        state.target_addr = best_win.address
        tag_win(state.target_addr, true)
    end
end

local function watch_release(my_id)
    hl.timer(function()
        if not state.selecting or state.press_id ~= my_id then return end
        local d_held = hl.is_key_down("d") or hl.is_key_down("D")
        local super_held = hl.is_key_down("Super_L") or hl.is_key_down("Super_R")
        if not d_held or not super_held then
            finish_select_mode()
            return
        end
        watch_release(my_id)
    end, { timeout = POLL_MS, type = "oneshot" })
end

local function enter_select_mode(my_id)
    local d_held = hl.is_key_down("d") or hl.is_key_down("D")
    local super_held = hl.is_key_down("Super_L") or hl.is_key_down("Super_R")
    if not d_held or not super_held then
        state.d_down = false
        handle_tap()
        return
    end

    local src = hl.get_active_window()
    local ws  = hl.get_active_workspace()
    if not src or not ws then
        state.d_down = false
        return
    end

    -- If source window is currently maximized, unmaximize so all windows on the monitor are visible
    if src.fullscreen == 1 then
        hl.dispatch(hl.dsp.window.fullscreen({ mode = "maximized", action = "unset" }))
    end

    state.selecting   = true
    state.ws_id       = ws.id
    state.ws_name     = ws.name
    state.src_addr    = src.address
    state.target_addr = nil

    tag_win(state.src_addr, true)
    hl.dispatch(hl.dsp.submap(SUBMAP_NAME))
    watch_release(my_id)
end

-- Replace default SUPER + D bind BEFORE defining submap so unbind doesn't strip submap binds
hl.unbind("SUPER + D")

-- Submap active while holding Super+D
hl.define_submap(SUBMAP_NAME, function()
    -- Arrow keys while Super is held (primary flow: hold Super+D, tap arrows)
    hl.bind("SUPER + Left",  function() navigate("left")  end)
    hl.bind("SUPER + Right", function() navigate("right") end)
    hl.bind("SUPER + Up",    function() navigate("up")    end)
    hl.bind("SUPER + Down",  function() navigate("down")  end)
    -- Bare arrow keys fallback
    hl.bind("Left",  function() navigate("left")  end)
    hl.bind("Right", function() navigate("right") end)
    hl.bind("Up",    function() navigate("up")    end)
    hl.bind("Down",  function() navigate("down")  end)

    -- Swallow repeated D press while holding Super+D so it doesn't leak into apps
    hl.bind("SUPER + D", hl.dsp.no_op())

    -- Release either D or Super to finish and apply side-by-side maximize
    hl.bind("SUPER + D",       finish_select_mode, { release = true })
    hl.bind("D",               finish_select_mode, { release = true })
    hl.bind("SUPER + SUPER_L", finish_select_mode, { release = true })
    hl.bind("SUPER + SUPER_R", finish_select_mode, { release = true })

    -- Cancel cleanly with Escape
    hl.bind("SUPER + Escape",  cancel_select_mode)
    hl.bind("Escape",          cancel_select_mode)
end)

hl.bind("SUPER + D", function()
    if state.selecting then return end
    state.press_id = state.press_id + 1
    state.d_down   = true
    local my_id    = state.press_id

    hl.timer(function()
        if state.press_id == my_id and state.d_down and not state.selecting then
            enter_select_mode(my_id)
        end
    end, { timeout = HOLD_MS, type = "oneshot" })
end, { description = "Window: Maximize (tap) / Side-by-side Split Picker (hold)" })

hl.bind("SUPER + D", function()
    if state.selecting then
        finish_select_mode()
        return
    end
    if state.d_down then
        state.d_down   = false
        state.press_id = state.press_id + 1
        handle_tap()
    end
end, { release = true })
