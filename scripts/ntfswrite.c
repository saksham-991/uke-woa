/* ntfswrite.c -- modify an NTFS image WITHOUT mounting it.
 *
 * Why this exists: on this Android tablet the loop driver silently drops
 * writes (verified: raw O_RDWR loop writes never reach the backing file), so
 * FUSE-mounted edits of a win.img vanish at unmount. libntfs-3g works entirely
 * in userspace and persists correctly (ntfscp is proof).
 *
 * Commands:
 *   ntfswrite <volume> mkdir <ntfs-path>
 *   ntfswrite <volume> put   <local-file> <ntfs-path>
 *
 * Build (Termux):
 *   clang -O2 -I$PREFIX/include/ntfs-3g ntfswrite.c -o ntfswrite -lntfs-3g
 */
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include <ntfs-3g/attrib.h>
#include <ntfs-3g/dir.h>
#include <ntfs-3g/inode.h>
#include <ntfs-3g/layout.h>
#include <ntfs-3g/unistr.h>
#include <ntfs-3g/volume.h>

static ntfs_volume *open_vol(const char *path)
{
    ntfs_volume *vol = ntfs_mount(path, 0);
    if (!vol) {
        fprintf(stderr, "ntfs_mount(%s) failed: %s\n", path, strerror(errno));
        exit(2);
    }
    return vol;
}

static ntfs_inode *parent_of(ntfs_volume *vol, const char *path, char **leaf_out)
{
    char *dup = strdup(path);
    if (!dup) exit(2);
    char *slash = strrchr(dup, '/');
    if (!slash || !slash[1]) {
        fprintf(stderr, "bad path: %s\n", path);
        exit(2);
    }
    *leaf_out = strdup(slash + 1);
    if (slash == dup) {
        slash[1] = '\0';          /* top level: parent is the volume root */
    } else {
        *slash = '\0';
    }
    ntfs_inode *dir = ntfs_pathname_to_inode(vol, NULL, dup);
    if (!dir) {
        fprintf(stderr, "directory not found: %s\n", dup);
        exit(3);
    }
    free(dup);
    return dir;
}

static int do_mkdir(ntfs_volume *vol, const char *path)
{
    char *leaf = NULL;
    ntfs_inode *dir = parent_of(vol, path, &leaf);
    ntfschar *uname = NULL;
    int ulen = ntfs_mbstoucs(leaf, &uname);
    if (ulen < 0) { fprintf(stderr, "name conversion failed\n"); return 2; }
    if (ntfs_inode_lookup_by_name(dir, uname, ulen) != (u64)-1) {
        printf("mkdir: %s already exists\n", path);
    } else {
        ntfs_inode *ni = ntfs_create(dir, 0, uname, (u8)ulen, S_IFDIR);
        if (!ni) { fprintf(stderr, "mkdir failed: %s (%s)\n", path, strerror(errno)); return 4; }
        ntfs_inode_close(ni);
        printf("mkdir: %s\n", path);
    }
    free(uname); free(leaf);
    ntfs_inode_close(dir);
    return 0;
}

static int do_put(ntfs_volume *vol, const char *local, const char *path)
{
    int fd = open(local, O_RDONLY);
    if (fd < 0) { perror(local); return 2; }
    struct stat st;
    fstat(fd, &st);
    char *leaf = NULL;
    ntfs_inode *dir = parent_of(vol, path, &leaf);
    ntfschar *uname = NULL;
    int ulen = ntfs_mbstoucs(leaf, &uname);
    if (ulen < 0) { fprintf(stderr, "name conversion failed\n"); return 2; }

    u64 inum = ntfs_inode_lookup_by_name(dir, uname, ulen);
    ntfs_inode *ni = NULL;
    if (inum != (u64)-1) {
        ni = ntfs_inode_open(vol, inum);       /* overwrite semantics */
    } else {
        ni = ntfs_create(dir, 0, uname, (u8)ulen, S_IFREG);
    }
    if (!ni) { fprintf(stderr, "create failed: %s (%s)\n", path, strerror(errno)); return 4; }

    ntfs_attr *na = ntfs_attr_open(ni, AT_DATA, AT_UNNAMED, 0);
    if (!na) { fprintf(stderr, "data attr open failed\n"); return 4; }
    if (ntfs_attr_truncate(na, (s64)st.st_size)) { fprintf(stderr, "truncate failed\n"); return 4; }
    char buf[1 << 20];
    s64 pos = 0;
    ssize_t n;
    while ((n = read(fd, buf, sizeof buf)) > 0) {
        s64 w = ntfs_attr_pwrite(na, pos, n, buf);
        if (w != n) { fprintf(stderr, "write failed at %lld: %s\n", (long long)pos, strerror(errno)); return 4; }
        pos += n;
    }
    close(fd);
    ntfs_attr_close(na);
    if (ntfs_inode_close(ni)) { fprintf(stderr, "inode close failed\n"); return 4; }
    ntfs_inode_close(dir);
    if (uname) free(uname);
    free(leaf);
    printf("put: %s -> %s (%lld bytes)\n", local, path, (long long)pos);
    return 0;
}

int main(int argc, char **argv)
{
    if (argc < 4) {
        fprintf(stderr, "usage: %s <volume> mkdir|put|ls ...\n", argv[0]);
        return 2;
    }
    ntfs_volume *vol = open_vol(argv[1]);
    int rc = 0;
    if (!strcmp(argv[2], "mkdir")) rc = do_mkdir(vol, argv[3]);
    else if (!strcmp(argv[2], "put") && argc >= 5) rc = do_put(vol, argv[3], argv[4]);
    else { fprintf(stderr, "unknown command\n"); rc = 2; }
    ntfs_umount(vol, FALSE);
    return rc;
}
