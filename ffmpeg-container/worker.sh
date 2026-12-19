#!/bin/sh
JOBS=/media/jobs
mkdir -p "$JOBS"
echo "ffmpeg worker watching $JOBS"

while true; do
  for job in "$JOBS"/*/; do
    [ -f "${job}ready" ] || continue
    rm -f "${job}ready"          # claim the job so it is not processed twice

    if [ -f "${job}probe" ]; then
      # ffprobe mode: return format and stream metadata as JSON
      if [ -f "${job}frames" ]; then
        ( cd "$job" && ffprobe -v error -select_streams v:0 -show_entries frame=pict_type,pkt_size -of json input ) \
          > "${job}output.json" 2> "${job}err"
      else
        ( cd "$job" && ffprobe -v error -show_format -show_streams -of json input ) \
          > "${job}output.json" 2> "${job}err"
      fi
      rc=$?
    elif [ -f "${job}cmd" ]; then
      # generic job: one ffmpeg argument per line, paths relative to the job folder
      set --
      while IFS= read -r line; do set -- "$@" "$line"; done < "${job}cmd"
      ( cd "$job" && ffmpeg -hide_banner -nostdin -nostats -y "$@" ) 2> "${job}err"
      rc=$?
    else
      # resize job (unchanged): width, height, sws flag (may be empty), one per line
      { IFS= read -r width; IFS= read -r height; IFS= read -r flag; } < "${job}args"
      if [ -n "$flag" ]; then
        ffmpeg -hide_banner -loglevel error -nostdin -y -i "${job}input" \
          -vf "scale=${width}:${height}" -sws_flags "$flag" "${job}output.png" 2> "${job}err"
      else
        ffmpeg -hide_banner -loglevel error -nostdin -y -i "${job}input" \
          -vf "scale=${width}:${height}" "${job}output.png" 2> "${job}err"
      fi
      rc=$?
    fi

    if [ "$rc" -eq 0 ]; then touch "${job}done"; else touch "${job}error"; fi
  done
  sleep 0.1
done
