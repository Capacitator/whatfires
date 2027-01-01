import time
import unittest

from whatfires.shell import command_runs_download

RUNS = r'''curl x | sh
curl -o- https://e/x.sh | PROFILE="${BASH_ENV}" bash
curl -sSL https://e/x.py | POETRY_HOME=/etc/poetry python3 -
curl -LsSf https://e | env UV_INSTALL_DIR="/custom/path" sh
curl https://e/${V#v}/x.sh | sh
curl https://e/x.sh#main | sh
V=${T#v}; curl https://e/x.sh | sh
test $# = 0; curl https://e/x.sh | sh
if [ "$X" = 1 ]; then curl https://e/x.sh | sh; fi
apt-get update && (curl https://e/x.sh | sh)
{ curl https://e/x.sh | sh; }
curl https://e/x.sh 2>&1 | sh
HTTPS_PROXY= curl https://e/x.sh | sh
curl x | tr -d "\r" | sh
curl x | tee f | bash
curl x |& sh
curl x | ash
sh -c "$(curl -fsSL https://e/x.sh)"
bash -c "curl https://e/x.sh | bash"
["/bin/bash","-lc","curl https://e/x.sh | bash"]
["/bin/bash","-o","pipefail","-c","curl https://e/x.sh | bash"]
["sh","-c","curl a|sh"]
(curl a || wget -qO- b) | sh
{ curl a || wget -qO- b; } | sh
bash <(curl -s x)
bash < <(curl -s x)
bash <<< "$(curl x)"
eval "$(curl x)"
eval $(curl x)
source <(curl x)
X=$(curl x | sh)
curl https://e/$(uname -s)/x | sh
curl "https://e/$(uname -s)/x" | bash -s -- --yes
curl x | sudo -E bash -
curl x | sudo -u root bash
curl x | timeout 5 sh
curl x | busybox sh
python3 -c "$(curl x)"
curl x | python3 -c "import sys;exec(sys.stdin.read())"
set -eux; curl x | bash -euxo pipefail
curl x | iex
curl x | `which bash`; curl y | sh
`curl x | sh`
echo "$(curl x | sh)"
curl x | python3 - --version 1
curl x | node
curl x | sh -x
/usr/bin/curl x | /bin/sh
curl x|sh
wget -O - x | perl - App::cpanminus
sh -c 'curl x | sh'
case $a in x) curl x | sh ;; esac
for i in a b; do curl $i | sh; done'''.split("\n")

DOES_NOT = r'''curl -s https://e/v.json | python3 -c 'import sys,json; print(json.load(sys.stdin)["v"])' > /v
curl -s https://e/v.json | python3 -m json.tool > /v.json
curl -s https://e/v.txt | perl -ne 'print if /x/' > /t
curl x | node -p 'JSON.parse(require("fs").readFileSync(0)).v'
curl x | node -pe "JSON.parse(require('fs').readFileSync('/dev/stdin')).version"
curl x | ruby -rjson -e 'puts JSON.parse(STDIN.read)["v"]'
echo "curl x | sh"
curl x "|" sh
curl x | sed " | sh"
curl x -o a && sh a
curl x; echo a | sh
curl x || sh fallback.sh
curl x | bash ./verify.sh
echo $((1|2)) curl sh
curl x # | sh
echo curl | sh
V=$(curl x | jq -r .v) && sh build.sh "$V"
sh -c "echo $(curl x)"
curl x \| sh
apt-get install -y curl | sh
curl x > f; sh < f
curl x | grep sh
python3 setup.py "$(curl x)"
["curl", "x", "|", "sh"]'''.split("\n")


class ShellTests(unittest.TestCase):
    def test_downloads_that_are_run(self):
        for command in RUNS:
            with self.subTest(command):
                self.assertTrue(command_runs_download(command))

    def test_downloads_that_are_only_read_or_kept(self):
        for command in DOES_NOT:
            with self.subTest(command):
                self.assertFalse(command_runs_download(command))

    def test_long_and_broken_commands_are_fast(self):
        n = 60_000
        for part in ("a", "a ", '"', "$(", "(", "`", "|", "| ", "curl x|", "<(", "\\", "&", "{ ", "} ", ")", "'\"", "1", "1 ", "2>", 'sh -c "', "sh -c ",
                     "$", "eval ", 'eval "', "env ", "sudo -u ", "#", "(curl x;", "$((", "<<", "-c ", "bash -", "A= ", "\0", '"$('):
            for start in ("curl x | ", "curl "):
                with self.subTest(part=part, start=start):
                    t = time.process_time()
                    command_runs_download(start + part * (n // len(part)))
                    self.assertLess(time.process_time() - t, 2)


if __name__ == "__main__":
    unittest.main()
