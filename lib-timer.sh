#!/usr/bin/env bash
# Live elapsed build timer & stage duration summary for ImagineOS build scripts

BUILD_START_TS="${BUILD_START_TS:-$(date +%s)}"
_TIMER_PID=""
_STAGE_LOG=()

fmt_duration() {
    local secs="$1"
    printf '%02d:%02d:%02d' $((secs / 3600)) $(((secs % 3600) / 60)) $((secs % 60))
}

_stop_timer_bg() {
    if [[ -n "${_TIMER_PID:-}" ]]; then
        pkill -P "$_TIMER_PID" 2>/dev/null || true
        kill "$_TIMER_PID" 2>/dev/null || true
        wait "$_TIMER_PID" 2>/dev/null || true
        _TIMER_PID=""
    fi
}

# Runs a command while displaying a live elapsed timer (terminal title + periodic elapsed line)
run_timed() {
    local label="$1"
    shift
    local stage_start
    stage_start="$(date +%s)"
    local total_now=$((stage_start - BUILD_START_TS))

    echo ""
    echo ">>> [$(fmt_duration "$total_now")] Starting: ${label}"

    # Background timer ticker (every 1s on terminal title + every 15s inline status so output never gets garbled)
    (
        local tick=0
        while true; do
            sleep 1
            tick=$((tick + 1))
            local now elapsed total
            now="$(date +%s)"
            elapsed=$((now - stage_start))
            total=$((now - BUILD_START_TS))
            if [[ -t 2 ]]; then
                printf '\033]0;%s | Stage %s | Total %s\007' "$label" "$(fmt_duration "$elapsed")" "$(fmt_duration "$total")" >&2
            fi
            if (( tick % 15 == 0 )); then
                printf '\r[Timer] %s — stage: %s | total: %s\n' "$label" "$(fmt_duration "$elapsed")" "$(fmt_duration "$total")" >&2
            fi
        done
    ) &
    _TIMER_PID=$!

    local rc=0
    "$@" || rc=$?

    _stop_timer_bg

    local stage_end stage_dur total_dur
    stage_end="$(date +%s)"
    stage_dur=$((stage_end - stage_start))
    total_dur=$((stage_end - BUILD_START_TS))
    _STAGE_LOG+=("$(printf '  %-42s %s' "$label" "$(fmt_duration "$stage_dur")")")

    if [[ "$rc" -eq 0 ]]; then
        echo "<<< [$(fmt_duration "$total_dur")] Finished: ${label} (took $(fmt_duration "$stage_dur"))"
    else
        echo "!!! [$(fmt_duration "$total_dur")] FAILED:   ${label} after $(fmt_duration "$stage_dur") (exit ${rc})" >&2
    fi
    return "$rc"
}

print_build_summary() {
    local build_name="$1"
    local iso_path="${2:-}"
    local total_dur=$(( $(date +%s) - BUILD_START_TS ))

    echo ""
    echo "=================================================================="
    echo "   Build Timing Summary: ${build_name}"
    echo "=================================================================="
    for line in "${_STAGE_LOG[@]}"; do
        echo "$line"
    done
    echo "------------------------------------------------------------------"
    printf "  %-42s %s\n" "TOTAL ELAPSED" "$(fmt_duration "$total_dur")"
    if [[ -n "$iso_path" && -f "$iso_path" ]]; then
        echo "  Output ISO: $(ls -lh "$iso_path" | awk '{print $5 "  " $9}')"
    fi
    echo "=================================================================="
}
