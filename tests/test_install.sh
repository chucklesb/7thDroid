#!/bin/bash
# End-to-end runs of 7thdroid.sh against fixture trees: the installer, Play, backups, restores, uninstall
# and the rest. The sections are in tests/install/*.sh and the helpers they share in
# tests/install/helpers.sh. Each section makes its own fixture home, so they run in parallel, one process
# each, and their output is printed whole and in order.
#
#   bash tests/test_install.sh                 every section, as many at a time as there are CPUs
#   bash tests/test_install.sh -j N            N at a time (JOBS=N does the same)
#   bash tests/test_install.sh --serial        one at a time, output as it happens: for debugging
#   bash tests/test_install.sh PATTERN...      only sections whose title matches a pattern (case is ignored)
#   bash tests/test_install.sh --list          the sections, numbered
#
# KEEP=1 leaves each section's fixture home behind. The exit status is 0 only when every check passed.
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=tests/install/helpers.sh
source "$HERE/install/helpers.sh"
for group in "$HERE"/install/*.sh; do
  [ "${group##*/}" = helpers.sh ] && continue
  # shellcheck source=/dev/null
  source "$group"
done

# --section N is how the runner starts a section: in a process of its own, which reports its counts to
# the file named by SECTION_COUNTS.
if [ "${1:-}" = --section ]; then
  echo "${SECTION_TITLES[$2]}"
  "${SECTION_FUNCS[$2]}"
  printf '%d %d\n' "$PASSED" "$FAILED" > "$SECTION_COUNTS"
  exit 0
fi

JOBS=${JOBS:-$(nproc 2>/dev/null || echo 2)}
PATTERNS=() LIST=0
while [ $# -gt 0 ]; do
  case $1 in
    -j) JOBS=${2:?-j needs a number}; shift 2 ;;
    -j*) JOBS=${1#-j}; shift ;;
    --serial) JOBS=1; shift ;;
    --list) LIST=1; shift ;;
    -h|--help) sed -n '2,/^HERE=/p' "${BASH_SOURCE[0]}" | sed '$d; s/^# \{0,1\}//'; exit 0 ;;
    -*) echo "Unknown option $1 (try --help)." >&2; exit 2 ;;
    *) PATTERNS+=("$1"); shift ;;
  esac
done
case $JOBS in ''|*[!0-9]*|0) echo "The number of jobs must be 1 or more." >&2; exit 2 ;; esac

# The sections to run, by index.
SELECTED=()
for i in "${!SECTION_TITLES[@]}"; do
  if [ ${#PATTERNS[@]} -eq 0 ]; then
    SELECTED+=("$i")
    continue
  fi
  for pattern in "${PATTERNS[@]}"; do
    if [[ ${SECTION_TITLES[$i],,} =~ ${pattern,,} ]]; then SELECTED+=("$i"); break; fi
  done
done
if [ "$LIST" = 1 ]; then
  for i in "${SELECTED[@]}"; do
    printf '%2d  %s%s\n' "$i" "${SECTION_TITLES[$i]}" "$([ "${SECTION_EXCLUSIVE[$i]}" = 1 ] && echo ' (alone)')"
  done
  exit 0
fi
[ ${#SELECTED[@]} -gt 0 ] || { echo "No section matches." >&2; exit 2; }

# One run at a time on a machine: the section that needs it alone starts a process named steam, which
# every run's installer would see.
exec 9> "${TMPDIR:-/tmp}/7thdroid-install-tests.lock"
flock -n 9 || { echo "Another run of tests/test_install.sh is in progress; wait for it to finish." >&2; exit 2; }

# Each section gets a TMPDIR of its own, so the fixture homes and the app's own temporary files of
# different sections never share a folder, and one place holds everything to clean up.
RUN_DIR=$(mktemp -d)
finish() {
  # a stop (Ctrl-C) takes the sections' processes with it
  trap - INT TERM EXIT
  # shellcheck disable=SC2046 # one word per process id
  [ -z "$(jobs -p)" ] || kill -- $(jobs -p) 2>/dev/null
  if [ -n "${KEEP:-}" ]; then echo "Kept $RUN_DIR"; else rm -rf -- "$RUN_DIR"; fi
}
trap 'finish; exit 130' INT TERM
trap finish EXIT

# Compiled once, before anything runs in parallel: a section that copies lib/ must not meet another
# section's half-written .pyc.
python3 -m compileall -q "$REPO/lib" >/dev/null 2>&1 || true

TOTAL_PASSED=0 TOTAL_FAILED=0 BROKEN=()

# run_section INDEX - one section in a process of its own, its output to stdout.
run_section() {
  mkdir -p "$RUN_DIR/tmp.$1"
  TMPDIR=$RUN_DIR/tmp.$1 SECTION_COUNTS=$RUN_DIR/counts.$1 bash "${BASH_SOURCE[0]}" --section "$1" < /dev/null 2>&1 9>&-
}

# tally INDEX - adds a finished section's counts. A section that stopped before it could count (an unset
# variable, a failed source) is a failure.
tally() {
  local passed failed
  if [ -f "$RUN_DIR/counts.$1" ]; then
    read -r passed failed < "$RUN_DIR/counts.$1"
    TOTAL_PASSED=$((TOTAL_PASSED + passed)) TOTAL_FAILED=$((TOTAL_FAILED + failed))
    [ "$failed" -eq 0 ] || BROKEN+=("${SECTION_TITLES[$1]}")
  else
    printf '  FAIL the section stopped before it finished\n'
    TOTAL_FAILED=$((TOTAL_FAILED + 1))
    BROKEN+=("${SECTION_TITLES[$1]} (stopped early)")
  fi
}

if [ "$JOBS" -eq 1 ]; then
  # The section's own output as it happens, so a hang can be seen.
  for i in "${SELECTED[@]}"; do
    start=$SECONDS
    run_section "$i"
    echo $((SECONDS - start)) > "$RUN_DIR/done.$i"
    tally "$i"
  done
else
  # Sections that need the machine to themselves go first, one at a time; the rest then fill the slots.
  # Output is printed in the order of the sections, whenever the ones before it are done.
  QUEUE=()
  for i in "${SELECTED[@]}"; do [ "${SECTION_EXCLUSIVE[$i]}" = 1 ] && QUEUE+=("$i"); done
  for i in "${SELECTED[@]}"; do [ "${SECTION_EXCLUSIVE[$i]}" = 1 ] || QUEUE+=("$i"); done
  next=0 printed=0
  while [ "$printed" -lt ${#SELECTED[@]} ]; do
    running=0
    for ((n = 0; n < next; n++)); do [ -f "$RUN_DIR/done.${QUEUE[$n]}" ] || running=$((running + 1)); done
    while [ "$next" -lt ${#QUEUE[@]} ] && [ "$running" -lt "$JOBS" ]; do
      i=${QUEUE[$next]}
      # An exclusive section waits for the running ones, and the ones after it wait for it.
      if [ "${SECTION_EXCLUSIVE[$i]}" = 1 ] && [ "$running" -gt 0 ]; then break; fi
      if [ "$next" -gt 0 ]; then
        last=${QUEUE[$((next - 1))]}
        if [ "${SECTION_EXCLUSIVE[$last]}" = 1 ] && [ ! -f "$RUN_DIR/done.$last" ]; then break; fi
      fi
      (
        start=$SECONDS
        run_section "$i" > "$RUN_DIR/out.$i"
        echo $((SECONDS - start)) > "$RUN_DIR/done.$i"
      ) &
      next=$((next + 1)) running=$((running + 1))
      [ "${SECTION_EXCLUSIVE[$i]}" = 1 ] && break
    done
    while [ "$printed" -lt ${#SELECTED[@]} ] && [ -f "$RUN_DIR/done.${SELECTED[$printed]}" ]; do
      cat "$RUN_DIR/out.${SELECTED[$printed]}"
      tally "${SELECTED[$printed]}"
      printed=$((printed + 1))
    done
    [ "$printed" -lt ${#SELECTED[@]} ] && sleep 0.2
  done
  wait
fi

# The slowest sections, for whoever is tuning the suite.
SLOWEST=$(for i in "${SELECTED[@]}"; do
  printf '%s\t%s\n' "$(cat "$RUN_DIR/done.$i")" "${SECTION_TITLES[$i]}"
done | sort -rn | head -n 3)
printf '\nSlowest sections (seconds):\n'
while IFS= read -r line; do printf '  %s\n' "$line"; done <<< "$SLOWEST"
if [ ${#BROKEN[@]} -gt 0 ]; then
  printf '\nSections with failures:\n'
  printf '  %s\n' "${BROKEN[@]}"
fi
printf '\n%d passed, %d failed\n' "$TOTAL_PASSED" "$TOTAL_FAILED"
[ "$TOTAL_FAILED" -eq 0 ]
