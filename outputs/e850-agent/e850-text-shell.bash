# Source this file in Bash so directory changes affect the calling terminal.

_e850_shell_help() {
    printf '%s\n' \
        'e850 "홈으로 이동해 줘"' \
        'e850 "최상위 폴더로 이동해 줘"' \
        'e850 "상위 폴더로 이동해 줘"' \
        "e850 '\"/path with spaces\"로 이동해 줘'" \
        'e850 "현재 위치 알려 줘"' \
        'e850 "현재 폴더 목록 보여 줘"' \
        'e850만 입력하면 연속 입력을 시작합니다. /quit으로 일반 셸로 돌아옵니다.'
}

_e850_shell_cd() {
    local directory=$1 CDPATH=
    if [[ $directory == \"*\" || $directory == \'*\' ]]; then
        directory=${directory:1:${#directory}-2}
    fi
    case $directory in
        '~') directory=$HOME ;;
        '~/'*) directory=$HOME/${directory:2} ;;
    esac
    printf '+ cd -- %q\n' "$directory"
    builtin cd -- "$directory" && builtin pwd
}

_e850_shell_request() {
    local request=$1 directory
    local ending='[[:space:]]*(줘요|줘|주세요)?[[:space:]]*[.!?]?$'
    local move='^(.+(으로|로))[[:space:]]*(이동해|가)'
    local location='^(현재[[:space:]]*)?(위치|경로|작업[[:space:]]*경로)(를)?[[:space:]]*(보여|알려)'
    local listing='^((현재|작업)[[:space:]]*)?(폴더|디렉터리)(의)?([[:space:]]*(목록|내용)(을)?)?[[:space:]]*(보여|알려)'

    request=${request#"${request%%[![:space:]]*}"}
    request=${request%"${request##*[![:space:]]}"}
    if [[ $request == /도움말 || $request == --help ]]; then
        _e850_shell_help
    elif [[ $request == cd ]]; then
        _e850_shell_cd "$HOME"
    elif [[ $request =~ ^cd[[:space:]]+(.+)$ ]]; then
        _e850_shell_cd "${BASH_REMATCH[1]}"
    elif [[ $request =~ $move$ending ]]; then
        directory=${BASH_REMATCH[1]}
        case $directory in
            *으로) directory=${directory%으로} ;;
            *로) directory=${directory%로} ;;
        esac
        directory=${directory%"${directory##*[![:space:]]}"}
        case $directory in
            홈|내\ 홈|홈\ 폴더|home) directory=$HOME ;;
            루트|루트\ 폴더|최상위|최상위\ 폴더|파일시스템\ 최상위\ 폴더|root) directory=/ ;;
            상위|상위\ 폴더|한\ 단계\ 위) directory=.. ;;
        esac
        _e850_shell_cd "$directory"
    elif [[ $request == pwd || $request =~ $location$ending ]]; then
        printf '%s\n' '+ pwd'
        builtin pwd
    elif [[ $request == ls || $request == 'ls -la' || $request =~ $listing$ending ]]; then
        printf '%s\n' '+ ls -la'
        command ls -la
    else
        printf '%s\n' '지원하는 요청은 폴더 이동, 현재 위치 확인, 폴더 목록입니다. /도움말로 예를 볼 수 있어요.' >&2
        return 2
    fi
}

e850() {
    if (( $# )); then
        _e850_shell_request "$*"
        return
    fi

    local request
    printf '%s\n' 'E850 텍스트 셸 | /도움말 | /quit'
    while IFS= read -e -r -p "e850[$PWD]> " request; do
        case $request in
            /quit|/종료) return 0 ;;
            '') continue ;;
        esac
        _e850_shell_request "$request" || :
    done
}
