/* jobhunt.app's main program. macOS won't launch an app whose main program is a shell script, so this tiny native
   program just hands over to Contents/Resources/launch.sh (which starts desktop.py). It uses exec, so the app keeps
   the same process the whole time and the Dock shows jobhunt's name and icon. Built by scripts/build_mac_app.sh. */
#include <limits.h>
#include <libgen.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(void) {
    char exe[PATH_MAX], real[PATH_MAX], script[PATH_MAX];
    uint32_t size = sizeof exe;
    if (_NSGetExecutablePath(exe, &size) != 0 || realpath(exe, real) == NULL) return 1;
    /* real = .../jobhunt.app/Contents/MacOS/jobhunt  ->  .../jobhunt.app/Contents/Resources/launch.sh */
    snprintf(script, sizeof script, "%s/../Resources/launch.sh", dirname(real));
    execl("/bin/bash", "bash", script, (char *)NULL);
    perror("jobhunt: couldn't start launch.sh");
    return 1;
}
