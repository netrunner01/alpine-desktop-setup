# Only hand off a plain IPv4 DHCP stanza. Buffer first: a refusal emits no file.
BEGIN {
    if (target !~ /^[a-zA-Z0-9][a-zA-Z0-9_.-]*$/ || length(target) > 15 ||
        (mode != "validate" && mode != "handoff")) bad=1
}
{
    lines[NR]=$0
    text=$0
    sub(/#.*/, "", text)
    n=split(text, words, /[ \t]+/)
    # Strip leading whitespace for directive parsing.
    sub(/^[ \t]+/, "", text)
    n=split(text, words, /[ \t]+/)
    if (text == "") next
    if (words[1] == "source" || words[1] == "source-directory") bad=1
    if (words[1] == "iface") {
        in_target=(words[2] == target)
        if (in_target) {
            count++
            if (words[3] != "inet" || words[4] != "dhcp" || n != 4) bad=1
        }
    } else if (words[1] == "auto" || words[1] == "allow-auto" || words[1] == "allow-hotplug") {
        if (mode == "handoff") {
            out=words[1]; removed=0; remaining=0
            for (i=2; i<=n; i++) {
                if (words[i] == target) removed=1
                else if (words[i] != "") { out=out " " words[i]; remaining++ }
            }
            if (removed) {
                comment=""
                if (index($0,"#")) comment=" " substr($0,index($0,"#"))
                lines[NR]=(remaining ? out comment : "# ADS handoff: " $0)
            }
        }
        in_target=0
    } else if (in_target) bad=1
}
END {
    if (bad || count != 1) {
        print "UNVERIFIED: unsupported or ambiguous native DHCP configuration" > "/dev/stderr"
        exit 42
    }
    for (i=1; i<=NR; i++) print lines[i]
}
