# Shared by alsa.sh and wireplumber.sh. Put the activating config last.
manage_files() {
    local action=${1:-} i src dst
    if [[ $action != install && $action != uninstall ]] ||
       (( $# > 2 )) || [[ -n ${2:-} && $2 != --force ]]; then
        echo "Usage: $0 {install|uninstall} [--force]" >&2
        return 2
    fi

    # Check the whole set before making changes.
    for i in "${!sources[@]}"; do
        src=${sources[i]}
        dst=${targets[i]}
        if [[ ! -f $src || -L $dst || ( -e $dst && ! -f $dst ) ]]; then
            echo "Expected regular files for $src and $dst" >&2
            return 1
        fi
        if [[ -e $dst && ${2:-} != --force ]] && ! cmp -s -- "$src" "$dst"; then
            echo "$dst differs from the repository. Review it before using --force." >&2
            return 1
        fi
    done

    if [[ $action == install ]]; then
        for i in "${!sources[@]}"; do
            install -Dm644 -- "${sources[i]}" "${targets[i]}"
        done
    else
        for ((i=${#targets[@]}-1; i>=0; i--)); do
            rm -f -- "${targets[i]}"
        done
    fi
}
