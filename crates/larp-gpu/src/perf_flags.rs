//! Environment-variable feature flags for GPU CPU-overhead optimizations.
//! Every optimization defaults to ON; set `<FLAG>=0` or `<FLAG>=off` to
//! disable it for A/B testing without rebuilding.

use std::sync::OnceLock;

#[inline]
pub(crate) fn env_bool(cell: &OnceLock<bool>, var: &str, label: &str) -> bool {
    *cell.get_or_init(|| {
        let on = std::env::var_os(var)
            .is_none_or(|v| v != "0" && !v.eq_ignore_ascii_case("off"));
        tracing::info!(on, "perf: {label} ({var})");
        on
    })
}

#[inline]
pub(crate) fn fast_heap_tables() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    env_bool(&ON, "LARP_FAST_HEAP_TABLES", "fast heap table cache")
}

#[inline]
pub(crate) fn opt_copy_batch() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    env_bool(&ON, "LARP_OPT_COPY_BATCH", "copy-upload batching & coalescing")
}

/// `LARP_COALESCE_TEXTURES=0`: the texture events' and mip handles' copy
/// lists go to the graphics queue in a call each, ahead of the
/// submission's, instead of in its first call (larp-xmem 77f03d8).
#[inline]
pub(crate) fn opt_coalesce_textures() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    env_bool(&ON, "LARP_COALESCE_TEXTURES", "texture copy lists in the submission's own ExecuteCommandLists")
}

#[inline]
pub(crate) fn opt_view_mirror() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    env_bool(&ON, "LARP_OPT_VIEW_MIRROR", "descriptor view mirror fast path")
}

#[inline]
pub(crate) fn opt_list_reuse() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    env_bool(&ON, "LARP_OPT_LIST_REUSE", "command-list reset/recycle fast path")
}

#[inline]
pub(crate) fn opt_release_held() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    env_bool(
        &ON,
        "LARP_OPT_RELEASE_HELD",
        "non-blocking release_held + bounded COM reaper",
    )
}

/// Whether to install the title's native fence wait detour on supported builds.
pub fn opt_fence_wait() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    env_bool(&ON, "LARP_OPT_FENCE_WAIT", "title fence wait")
}

/// Off unless set to `1`: an experiment kept for A/B runs.
#[inline]
fn env_opt_in(cell: &OnceLock<bool>, var: &str, label: &str) -> bool {
    *cell.get_or_init(|| {
        let on = std::env::var(var).is_ok_and(|v| v.trim() == "1");
        tracing::info!(on, "perf: {label} ({var}, opt-in)");
        on
    })
}

/// `LARP_EARLY_COPY_FLUSH=1`: the copy queue's uploads are sent at the start
/// of a submission and its fence signalled at once (larpcity/larp PR #1959).
#[inline]
pub(crate) fn opt_early_copy_flush() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    env_opt_in(&ON, "LARP_EARLY_COPY_FLUSH", "early copy-queue submission & immediate copy_fence signal")
}

/// `LARP_ASYNC_SUBMIT=1`: the title's submissions, signals, waits and
/// presents run on a worker thread of ours, in order (larpcity/larp PR #1959).
#[inline]
pub(crate) fn opt_async_submit() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    env_opt_in(&ON, "LARP_ASYNC_SUBMIT", "async strict-FIFO larp-queue submission worker")
}

/// `LARP_OPT_SKIP_UNTOUCHED_LISTS=0` turns it off: a title list closed with
/// nothing recorded is not sent to ExecuteCommandLists (larpcity #1230).
#[inline]
pub(crate) fn opt_skip_untouched_lists() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    env_bool(
        &ON,
        "LARP_OPT_SKIP_UNTOUCHED_LISTS",
        "skip submitting untouched title command lists",
    )
}
