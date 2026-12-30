#define _GNU_SOURCE
#include <errno.h>
#include <grp.h>
#include <signal.h>
#include <poll.h>
#include <sys/wait.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/seccomp.h>

#if defined(__x86_64__)
#define HOST_ARCH AUDIT_ARCH_X86_64
#elif defined(__aarch64__)
#define HOST_ARCH AUDIT_ARCH_AARCH64
#else
#error Unsupported sandbox architecture
#endif
#define BLOCK(n) BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K, (n), 0, 1), BPF_STMT(BPF_RET|BPF_K, SECCOMP_RET_ERRNO | EPERM)
static void die(const char *s) { perror(s); _exit(125); }
static void limit(int resource, rlim_t amount) {
    struct rlimit val = {amount, amount};
    if (setrlimit(resource, &val)) die("setrlimit");
}
static void restrict_syscalls(void) {
    struct sock_filter code[] = {
        BPF_STMT(BPF_LD|BPF_W|BPF_ABS, offsetof(struct seccomp_data, arch)),
        BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K, HOST_ARCH, 1, 0),
        BPF_STMT(BPF_RET|BPF_K, SECCOMP_RET_KILL_PROCESS),
        BPF_STMT(BPF_LD|BPF_W|BPF_ABS, offsetof(struct seccomp_data, nr)),
#if defined(__x86_64__)
        BPF_JUMP(BPF_JMP|BPF_JGE|BPF_K, 0x40000000, 0, 1),
        BPF_STMT(BPF_RET|BPF_K, SECCOMP_RET_KILL_PROCESS),
        BLOCK(__NR_fork), BLOCK(__NR_vfork),
#endif
        BLOCK(__NR_clone), BLOCK(__NR_clone3),
        BLOCK(__NR_socket), BLOCK(__NR_socketpair), BLOCK(__NR_connect),
        BLOCK(__NR_bind), BLOCK(__NR_listen), BLOCK(__NR_accept), BLOCK(__NR_accept4),
        BLOCK(__NR_prctl), BLOCK(__NR_ptrace), BLOCK(__NR_process_vm_readv), BLOCK(__NR_process_vm_writev),
        BLOCK(__NR_kill), BLOCK(__NR_tkill), BLOCK(__NR_tgkill),
        BLOCK(__NR_pidfd_open), BLOCK(__NR_pidfd_getfd), BLOCK(__NR_pidfd_send_signal),
        BLOCK(__NR_mount), BLOCK(__NR_umount2), BLOCK(__NR_pivot_root), BLOCK(__NR_chroot),
        BLOCK(__NR_unshare), BLOCK(__NR_setns),
        BLOCK(__NR_bpf), BLOCK(__NR_perf_event_open), BLOCK(__NR_userfaultfd),
        BLOCK(__NR_io_uring_setup), BLOCK(__NR_io_uring_enter), BLOCK(__NR_io_uring_register),
        BLOCK(__NR_open_by_handle_at), BLOCK(__NR_name_to_handle_at),
        BLOCK(__NR_keyctl), BLOCK(__NR_add_key), BLOCK(__NR_request_key),
        BLOCK(__NR_memfd_create), BLOCK(__NR_execveat),
        BLOCK(__NR_init_module), BLOCK(__NR_finit_module), BLOCK(__NR_delete_module),
        BLOCK(__NR_reboot), BLOCK(__NR_kexec_load),
        BLOCK(__NR_msgget), BLOCK(__NR_msgsnd), BLOCK(__NR_msgrcv), BLOCK(__NR_msgctl),
        BLOCK(__NR_shmget), BLOCK(__NR_shmat), BLOCK(__NR_shmctl), BLOCK(__NR_semget), BLOCK(__NR_semop), BLOCK(__NR_semctl),
        BPF_STMT(BPF_RET|BPF_K, SECCOMP_RET_ALLOW)
    };
    struct sock_fprog program = {.len = (unsigned short)(sizeof(code)/sizeof(code[0])), .filter = code};
    if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)) die("no_new_privs");
    if (prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &program)) die("seccomp");
}
int main(int argc, char **argv) {
    if (argc != 3 || geteuid() != 0) { fputs("sandbox requires root and a jail path\n", stderr); return 125; }
    // The trusted server supplies the directory; user code never controls this argument.
    if (chroot(argv[1]) || chdir("/work")) die("chroot");
    int control = atoi(argv[2]);
    if (control < 3) _exit(125);
    if (setgroups(0, NULL) || setgid(65534) || setuid(65534)) die("drop privileges");
    if (getuid() != 65534 || geteuid() != 65534) die("verify uid");
    // Render doesn't grant CAP_KILL. A trusted supervisor shares the
    // interpreter UID and watches a private pipe owned by the server.
    pid_t supervisor = getpid();
    pid_t child = fork();
    if (child < 0) die("fork supervisor");
    if (child > 0) {
        struct pollfd cancel = {.fd = control, .events = POLLIN};
        int status;
        for (;;) {
            pid_t result = waitpid(child, &status, WNOHANG);
            if (result == child) break;
            if (result < 0 && errno != EINTR) die("waitpid");
            if (poll(&cancel, 1, 25) > 0) {
                if (kill(child, SIGKILL) && errno != ESRCH) die("cancel");
                while (waitpid(child, &status, 0) < 0) {
                    if (errno != EINTR) die("waitpid");
                }
                break;
            }
        }
        return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
    }
    close(control);
    // Also stop if the supervisor itself exits unexpectedly.
    if (prctl(PR_SET_PDEATHSIG, SIGKILL) != 0) die("pdeathsig");
    if (getppid() != supervisor) _exit(125);
    limit(RLIMIT_AS, 256UL*1024*1024);
    limit(RLIMIT_CPU, 8);
    limit(RLIMIT_FSIZE, 0);
    limit(RLIMIT_CORE, 0);
    limit(RLIMIT_NOFILE, 64);
    limit(RLIMIT_NPROC, 1);
    restrict_syscalls();
    char *const args[] = {"/opt/alif/alif", "/work/program.alif", NULL};
    char *const env[] = {"LANG=C.UTF-8", "LC_ALL=C.UTF-8", "HOME=/work", "PATH=/opt/alif", NULL};
    execve(args[0], args, env);
    die("exec alif");
}
