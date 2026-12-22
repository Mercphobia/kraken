---
name: kernel-module
description: Linux kernel module: kbuild, char dev, ioctl, dmesg
---

# Linux kernel module

## Skeleton

```c
#include <linux/module.h>
#include <linux/init.h>
#include <linux/fs.h>
#include <linux/uaccess.h>

static int major;
static int dev_open(struct inode *i, struct file *f) { return 0; }
static ssize_t dev_read(struct file *f, char __user *buf, size_t n,
                        loff_t *off) {
    char msg[] = "hello\n";
    if (*off >= sizeof(msg)) return 0;
    if (copy_to_user(buf, msg, sizeof(msg))) return -EFAULT;
    *off += sizeof(msg);
    return sizeof(msg);
}
static struct file_operations fops = {
    .owner = THIS_MODULE, .open = dev_open, .read = dev_read,
};
static int __init m_init(void) {
    major = register_chrdev(0, "hello", &fops);
    pr_info("hello: major %d\n", major);
    return 0;
}
static void __exit m_exit(void) { unregister_chrdev(major, "hello"); }
module_init(m_init); module_exit(m_exit);
MODULE_LICENSE("GPL");
```

`Makefile`: `obj-m += hello.o`; build: `make -C /lib/modules/$(uname
-r)/build M=$PWD modules`; load: `insmod hello.ko`, `mknod /dev/hello c
<major> 0`, `dmesg | tail`.

## Rules that keep it from crashing the box

- User pointers only with `copy_to_user`/`copy_from_user`; no `<string.h>`.
- No `printf` -- `pr_info/pr_err`; no floating point, no big stack
  arrays; spinlock for shared data in atomic context, mutex when it can
  sleep.
- Always `MODULE_LICENSE`; check `IS_ERR` on `kmalloc`/`class_create`.
- Module params: `module_param(x, int, 0444)` + `MODULE_PARM_DESC`.

## Alternative

- eBPF (`clang -target bpf`, `bpftool load`) for tracing without a module.

## Output

Module loads, dmesg prints, the device read/write works, rmmod clean.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `read`, `write`.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.
