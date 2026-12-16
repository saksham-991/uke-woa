#!/system/bin/sh
# backup-userdata.sh -- back up uke (Xiaomi Pad 7) userdata BEFORE repartitioning.
#
# Streams (or writes) a tar of /data/media + /data/data, excluding volatile
# per-app caches.  The backup must live OFF userdata: after the GPT surgery
# userdata is recreated, so anything left on it (including /sdcard) is GONE.
#
# Preferred use -- stream to a PC over adb (nothing is written on the tablet):
#   PC:  adb exec-out su -c 'sh backup-userdata.sh --stream' \
#          | tee userdata-backup.tar | sha256sum > userdata-backup.tar.sha256
#   PC:  sha256sum -c userdata-backup.tar.sha256
# (script input runs as root on the tablet; the pipe + hash run on the PC)
#
# Fallback -- stage a file on /sdcard, then pull it IMMEDIATELY.  Refused
# unless --allow-sdcard is given, and then only with repeated loud warnings,
# because /sdcard IS userdata and will be destroyed by repartitioning:
#   su -c 'sh backup-userdata.sh --out /sdcard/userdata-backup.tar --allow-sdcard'
#   adb pull /sdcard/userdata-backup.tar .
#
# Estimate only (the default; writes nothing anywhere):
#   su -c 'sh backup-userdata.sh --estimate'
#
# Safe to re-run: estimate mode writes nothing; archive mode refuses to
# overwrite an existing destination (use --force consciously), writes to a
# "<dest>.partial.PID" sibling first and renames only on full success, and
# verifies the result against a sha256 manifest it writes next to the archive.
#
# Verification (archive mode): sha256 of the tar -> "<dest>.sha256", a sorted
# member listing "<dest>.files.txt", and "<dest>.manifest.txt" (date, source
# sizes, file counts, exclusions).  Stream mode cannot embed a hash in the
# tar stream itself, so the PC-side sha256sum in the pipe above is the
# manifest -- verify it there before trusting the backup.
#
# Excluded (volatile / regenerable): <app>/cache, <app>/code_cache under
# /data/data, and app caches under /data/media/0/Android/data.  SELinux
# contexts are NOT preserved by tar restore; recreated userdata gets fresh
# contexts from Android/recovery on boot/format -- restore files into the
# recreated filesystem, do not expect a bare `tar -x` onto / to relabel.
#
# Offline test hook (never set on the tablet): USERDATA_BACKUP_SOURCES may
# override the source list and ALLOW_NONROOT_TEST=1 waives the root check,
# so the refusal/estimate/archive logic can be exercised on a host tree.
set -u
umask 077

MODE=estimate
OUT=""
ALLOW_SDCARD=0
FORCE=0
SKIP_LISTING=0
USE_GZIP=0
SOURCES=${USERDATA_BACKUP_SOURCES:-"/data/media /data/data"}

log() { printf '%s\n' "$*" >&2; }
fail() { log "ERROR: $*"; exit 1; }
warn() { log "WARNING: $*"; }

usage() {
    log "Usage:"
    log "  su -c 'sh backup-userdata.sh --estimate'          # default; sizes only"
    log "  su -c 'sh backup-userdata.sh --stream'            # tar to stdout (adb exec-out -> PC)"
    log "  su -c 'sh backup-userdata.sh --out PATH [--force] [--gzip] [--skip-listing]'"
    log "                                      # archive to PATH (refused on userdata)"
    log "  ... --out /sdcard/FILE --allow-sdcard             # loud-warning exception only"
    exit "${1:-0}"
}

while [ $# -gt 0 ]; do
    case "$1" in
        --estimate) MODE=estimate ;;
        --stream)   MODE=stream ;;
        --out)      MODE=archive; [ $# -ge 2 ] || fail "--out needs a PATH"; OUT=$2; shift ;;
        --allow-sdcard) ALLOW_SDCARD=1 ;;
        --force)    FORCE=1 ;;
        --skip-listing) SKIP_LISTING=1 ;;
        --gzip)     USE_GZIP=1 ;;
        -h|--help)  usage 0 ;;
        *)          fail "unknown argument: $1 (see --help)" ;;
    esac
    shift
done

[ "$(id -u)" = "0" ] || {
    if [ "${ALLOW_NONROOT_TEST:-}" = "1" ]; then
        warn "non-root test mode (ALLOW_NONROOT_TEST=1); never use on the tablet"
    else
        fail "must run as root on the tablet: su -c 'sh backup-userdata.sh --estimate'"
    fi
}
case "$MODE" in
    stream)  [ -z "$OUT" ] || fail "--stream takes no --out" ;;
    *)       [ "$ALLOW_SDCARD" = "0" ] || [ "$MODE" = "archive" ] \
                 || fail "--allow-sdcard only applies with --out" ;;
esac

# --- destination policy: never silently write onto userdata -----------------
is_userdata_path() {
    # Test hook only (requires ALLOW_NONROOT_TEST=1): treat a fake prefix
    # as "userdata" so host tests can exercise the refusal off-device.
    # Never set on the tablet -- root check above gates this branch.
    if [ "${ALLOW_NONROOT_TEST:-}" = "1" ] && [ -n "${FAKE_USERDATA_PREFIX:-}" ]; then
        case "$1" in
            "$FAKE_USERDATA_PREFIX"|"$FAKE_USERDATA_PREFIX"/*) return 0 ;;
        esac
        return 1
    fi
    case "$1" in
        /data|/data/*|/sdcard|/sdcard/*|/storage/emulated|/storage/emulated/*|\
        /storage/self/primary|/storage/self/primary/*|/mnt/user/*|\
        /mnt/media_rw/*|/mnt/pass_through/*) return 0 ;;
    esac
    return 1
}
canonical_dest() {  # existing parent only; symlinks resolved via pwd -P
    _dir=$(dirname -- "$1"); _base=$(basename -- "$1")
    [ -d "$_dir" ] || return 1
    _real=$(CDPATH= cd -- "$_dir" 2>/dev/null && pwd -P) || return 1
    printf '%s/%s' "$_real" "$_base"
}
loud_sdcard_warning() {
    log "****************************************************************"
    log "*** WARNING: THE BACKUP DESTINATION IS ON USERDATA (/sdcard) ***"
    log "*** userdata will be DESTROYED by the repartition/format      ***"
    log "*** phase. Pull this backup to a PC and VERIFY its sha256     ***"
    log "*** IMMEDIATELY. If the tablet is repartitioned first, this   ***"
    log "*** backup will be unrecoverable.                             ***"
    log "****************************************************************"
}

# --- estimate (always printed first; read-only) -----------------------------
estimate() {
    _raw_kib=0; _files=0
    for _src in $SOURCES; do
        [ -e "$_src" ] || fail "source not found: $_src"
        _kib=$(du -sk "$_src" 2>/dev/null | awk '{print $1}')
        _n=$(find "$_src" -type f 2>/dev/null | wc -l | tr -d ' ')
        _raw_kib=$((_raw_kib + ${_kib:-0})); _files=$((_files + ${_n:-0}))
        log "  $_src : ${_kib:-?} KiB, $_n files"
    done
    _cache_kib=0
    for _src in $SOURCES; do
        case "$_src" in */data/data|/data/data)
            _cache_kib=$(du -sk "$_src"/*/cache "$_src"/*/code_cache 2>/dev/null \
                | awk '{s+=$1} END{print s+0}') ;;
        esac
    done
    _est_kib=$((_raw_kib - ${_cache_kib:-0})); [ "$_est_kib" -lt 0 ] && _est_kib=0
    # NOTE: Android /system/bin/sh arithmetic is 32-bit and KiB*1024
    # overflows (~55e9 wraps negative) -- go through awk (exact < 2^53).
    _raw_bytes=$(awk -v k="$_raw_kib" 'BEGIN{printf "%.0f", k*1024}')
    _est_bytes=$(awk -v k="$_est_kib" 'BEGIN{printf "%.0f", k*1024}')
    log "ESTIMATE raw:      ${_raw_kib} KiB (${_raw_bytes} bytes), ${_files} files"
    log "ESTIMATE excluded volatile caches (measured): ${_cache_kib:-0} KiB"
    log "ESTIMATE archive payload (uncompressed, excl. tar headers):"
    log "  ${_est_kib} KiB (${_est_bytes} bytes, ~${_files} files minus cache files)"
    log "  tar adds 512 B header/dir overhead per member; plan free space"
    log "  on the PC (stream mode) accordingly. Live-system files may"
    log "  change during the run; counts are estimates, not a manifest."
    EST_RAW_KIB=$_raw_kib; EST_CACHE_KIB=${_cache_kib:-0}
    EST_PAYLOAD_KIB=$_est_kib; EST_FILES=$_files
}

# --- tar exclude list (in /tmp only, never on userdata) ---------------------
TMPDIR_WORK=""
PARTIAL=""
cleanup() {
    [ -n "$TMPDIR_WORK" ] && rm -rf "$TMPDIR_WORK" 2>/dev/null
    [ -n "$PARTIAL" ] && rm -f "$PARTIAL" 2>/dev/null
    return 0
}
trap 'rc=$?; cleanup; exit $rc' EXIT
trap 'exit 130' INT TERM

make_excludes() {
    _scratch_base=${TMPDIR:-/tmp}
    is_userdata_path "$_scratch_base" && _scratch_base=/tmp
    TMPDIR_WORK=$(mktemp -d "$_scratch_base/backup-userdata.XXXXXX" 2>/dev/null) \
        || fail "cannot create temp dir under $_scratch_base (refusing to use userdata for scratch)"
    EXCLUDE_FILE="$TMPDIR_WORK/excludes.txt"
    : > "$EXCLUDE_FILE"
    for _src in $SOURCES; do
        _rel=${_src#/}
        case "$_src" in
            */data/data|/data/data)
                printf '%s\n' "$_rel/*/cache" "$_rel/*/cache/*" \
                    "$_rel/*/code_cache" "$_rel/*/code_cache/*" >> "$EXCLUDE_FILE" ;;
            */media|/data/media)
                printf '%s\n' "$_rel/0/Android/data/*/cache" \
                    "$_rel/0/Android/data/*/cache/*" \
                    "$_rel/0/Android/data/*/code_cache" \
                    "$_rel/0/Android/data/*/code_cache/*" >> "$EXCLUDE_FILE" ;;
            *)
                printf '%s\n' "$_rel/*/cache" "$_rel/*/cache/*" \
                    "$_rel/*/code_cache" "$_rel/*/code_cache/*" >> "$EXCLUDE_FILE" ;;
        esac
    done
    tar_cmd() {  # tar_create OUTFILE-OR-DASH
        if [ "$USE_GZIP" = "1" ]; then
            tar -czf "$1" -X "$EXCLUDE_FILE" $SOURCES
        else
            tar -cf "$1" -X "$EXCLUDE_FILE" $SOURCES
        fi
    }
}

log "== backup-userdata: mode=$MODE gzip=$USE_GZIP sources: $SOURCES"
estimate

case "$MODE" in
    estimate)
        log "Estimate only -- nothing written. To back up for real prefer:"
        log "  adb exec-out su -c 'sh backup-userdata.sh --stream' | tee userdata-backup.tar | sha256sum > userdata-backup.tar.sha256"
        ;;

    stream)
        [ -t 1 ] && fail "stdout is a terminal; --stream must pipe to a PC file, e.g.: adb exec-out su -c 'sh backup-userdata.sh --stream' > userdata-backup.tar"
        make_excludes
        log "STREAMING tar to stdout now (all diagnostics stay on stderr)."
        log "On the PC: sha256sum -c userdata-backup.tar.sha256 must pass"
        log "before any repartitioning. Do NOT interrupt the stream."
        tar_cmd -
        _rc=$?
        [ "$_rc" = "0" ] || fail "tar stream failed (rc=$_rc); PC-side backup is INCOMPLETE"
        log "STREAM DONE rc=0."
        ;;

    archive)
        [ -n "$OUT" ] || fail "--out needs a PATH"
        # Raw-path refusal first (covers /sdcard even via symlink spellings
        # users type), then canonical-parent refusal.
        if is_userdata_path "$OUT"; then
            [ "$ALLOW_SDCARD" = "1" ] || fail "REFUSING to write backup onto userdata: $OUT -- userdata (/data, /sdcard) is what gets recreated. Stream to a PC (--stream) or pass --allow-sdcard consciously."
            loud_sdcard_warning
        fi
        CANON=$(canonical_dest "$OUT") \
            || fail "destination parent does not exist: $(dirname -- "$OUT") (not creating directories on the tablet)"
        if is_userdata_path "$CANON" && [ "$CANON" != "$OUT" ]; then
            [ "$ALLOW_SDCARD" = "1" ] || fail "REFUSING: $OUT resolves to userdata path $CANON"
            loud_sdcard_warning
        fi
        if [ -e "$CANON" ] && [ "$FORCE" != "1" ]; then
            fail "destination already exists: $CANON -- refusing to overwrite (re-run safe). Use --force only if you mean to replace it."
        fi
        make_excludes
        PARTIAL="$CANON.partial.$$"
        [ -e "$PARTIAL" ] && fail "stale partial file present: $PARTIAL (inspect/remove manually)"
        [ "$ALLOW_SDCARD" = "1" ] && is_userdata_path "$CANON" && loud_sdcard_warning
        log "Writing $CANON via partial $PARTIAL ..."
        tar_cmd "$PARTIAL" || fail "tar failed; partial removed, previous destination untouched"
        _size=$(wc -c < "$PARTIAL" | tr -d ' ')
        _hash=$(sha256sum "$PARTIAL" | awk '{print $1}')
        [ -n "$_hash" ] || fail "sha256sum produced no hash; partial removed"
        mv "$PARTIAL" "$CANON" || fail "rename partial -> destination failed"
        PARTIAL=""
        _base=$(basename -- "$CANON")
        printf '%s  %s\n' "$_hash" "$_base" > "$CANON.sha256"
        _listed=0
        if [ "$SKIP_LISTING" != "1" ]; then
            tar -tf "$CANON" > "$CANON.files.txt" \
                || warn "member listing failed (archive may still be intact; verify sha256)"
            _listed=$(wc -l < "$CANON.files.txt" 2>/dev/null | tr -d ' ')
        fi
        {
            printf 'backup-userdata manifest\n'
            printf 'date=%s\n' "$(date '+%Y-%m-%d %H:%M:%S %z' 2>/dev/null)"
            printf 'device=%s\n' "$(getprop ro.product.device 2>/dev/null || uname -n 2>/dev/null)"
            printf 'mode=archive gzip=%s\n' "$USE_GZIP"
            printf 'sources=%s\n' "$SOURCES"
            printf 'estimate_raw_kib=%s estimate_cache_excluded_kib=%s estimate_payload_kib=%s estimate_files=%s\n' \
                "$EST_RAW_KIB" "$EST_CACHE_KIB" "$EST_PAYLOAD_KIB" "$EST_FILES"
            printf 'archive=%s bytes=%s sha256=%s listed_members=%s\n' \
                "$CANON" "$_size" "$_hash" "$_listed"
            printf 'excludes:\n'; cat "$EXCLUDE_FILE"
            printf 'verify_on_pc_or_tablet: sha256sum -c %s.sha256\n' "$CANON"
        } > "$CANON.manifest.txt"
        # self-verify against the manifest we just wrote
        _dir=$(dirname -- "$CANON")
        _recheck=$(CDPATH= cd -- "$_dir" 2>/dev/null && sha256sum "$_base" | awk '{print $1}')
        [ "$_recheck" = "$_hash" ] || fail "VERIFY FAILED: sha256 mismatch after rename ($CANON)"
        log "VERIFY PASS: sha256($_base) = $_hash"
        log "Wrote: $CANON (${_size} bytes) + .sha256 + .manifest.txt + .files.txt"
        log "Manifest: $CANON.manifest.txt ; listing members: $_listed"
        [ "$ALLOW_SDCARD" = "1" ] && is_userdata_path "$CANON" && loud_sdcard_warning
        log "Next: pull a PC/off-device copy and run: sha256sum -c $CANON.sha256"
        ;;
esac
exit 0
