# Functions that programs for Windows call very often, or that must keep the registers of the caller: they run inside of the program,
# without a call to the system. os/make/cpu.py turns them into os/native.txt, one line for each.
memcpy:
memmove:
RtlMoveMemory:
RtlCopyMemory:
    movq %rsi, %r10
    movq %rdi, %r11
    movq %rcx, %rax
    movq %rcx, %rdi
    movq %rdx, %rsi
    movq %r8, %rcx
    cmpq %rsi, %rdi
    jbe 1f
    leaq (%rsi,%rcx), %rdx
    cmpq %rdx, %rdi
    jae 1f
    leaq -1(%rdi,%rcx), %rdi
    leaq -1(%rsi,%rcx), %rsi
    std
    rep movsb
    cld
    jmp 2f
1:  rep movsb
2:  movq %r10, %rsi
    movq %r11, %rdi
    ret
memset:
    movq %rdi, %r11
    movq %rcx, %r9
    movq %rcx, %rdi
    movl %edx, %eax
    movq %r8, %rcx
    rep stosb
    movq %r9, %rax
    movq %r11, %rdi
    ret
RtlZeroMemory:
    movq %rdi, %r11
    movq %rcx, %rdi
    xorl %eax, %eax
    movq %rdx, %rcx
    rep stosb
    movq %r11, %rdi
    ret
strlen:
    xorl %eax, %eax
1:  cmpb $0, (%rcx,%rax)
    je 2f
    incq %rax
    jmp 1b
2:  ret
wcslen:
    xorl %eax, %eax
1:  cmpw $0, (%rcx,%rax,2)
    je 2f
    incq %rax
    jmp 1b
2:  ret
memcmp:
    xorl %r9d, %r9d
1:  cmpq %r8, %r9
    jae 2f
    movzbl (%rcx,%r9), %eax
    movzbl (%rdx,%r9), %r10d
    incq %r9
    subl %r10d, %eax
    je 1b
    ret
2:  xorl %eax, %eax
    ret
strcmp:
1:  movzbl (%rcx), %eax
    movzbl (%rdx), %r8d
    incq %rcx
    incq %rdx
    subl %r8d, %eax
    jne 2f
    testl %r8d, %r8d
    jne 1b
2:  ret
wcscmp:
1:  movzwl (%rcx), %eax
    movzwl (%rdx), %r8d
    addq $2, %rcx
    addq $2, %rdx
    subl %r8d, %eax
    jne 2f
    testl %r8d, %r8d
    jne 1b
2:  ret
strcpy:
    movq %rcx, %rax
1:  movzbl (%rdx), %r8d
    movb %r8b, (%rcx)
    incq %rcx
    incq %rdx
    testl %r8d, %r8d
    jne 1b
    ret
wcscpy:
    movq %rcx, %rax
1:  movzwl (%rdx), %r8d
    movw %r8w, (%rcx)
    addq $2, %rcx
    addq $2, %rdx
    testl %r8d, %r8d
    jne 1b
    ret
_setjmp:
_setjmpex:
setjmp:
__intrinsic_setjmp:
__intrinsic_setjmpex:
    movq %rdx, 0(%rcx)
    movq %rbx, 8(%rcx)
    leaq 8(%rsp), %rax
    movq %rax, 16(%rcx)
    movq %rbp, 24(%rcx)
    movq %rsi, 32(%rcx)
    movq %rdi, 40(%rcx)
    movq %r12, 48(%rcx)
    movq %r13, 56(%rcx)
    movq %r14, 64(%rcx)
    movq %r15, 72(%rcx)
    movq (%rsp), %rax
    movq %rax, 80(%rcx)
    stmxcsr 88(%rcx)
    movdqu %xmm6, 96(%rcx)
    movdqu %xmm7, 112(%rcx)
    movdqu %xmm8, 128(%rcx)
    movdqu %xmm9, 144(%rcx)
    movdqu %xmm10, 160(%rcx)
    movdqu %xmm11, 176(%rcx)
    movdqu %xmm12, 192(%rcx)
    movdqu %xmm13, 208(%rcx)
    movdqu %xmm14, 224(%rcx)
    movdqu %xmm15, 240(%rcx)
    xorl %eax, %eax
    ret
longjmp:
    movl %edx, %eax
    testl %eax, %eax
    jne 1f
    incl %eax
1:  movq 8(%rcx), %rbx
    movq 24(%rcx), %rbp
    movq 32(%rcx), %rsi
    movq 40(%rcx), %rdi
    movq 48(%rcx), %r12
    movq 56(%rcx), %r13
    movq 64(%rcx), %r14
    movq 72(%rcx), %r15
    ldmxcsr 88(%rcx)
    movdqu 96(%rcx), %xmm6
    movdqu 112(%rcx), %xmm7
    movdqu 128(%rcx), %xmm8
    movdqu 144(%rcx), %xmm9
    movdqu 160(%rcx), %xmm10
    movdqu 176(%rcx), %xmm11
    movdqu 192(%rcx), %xmm12
    movdqu 208(%rcx), %xmm13
    movdqu 224(%rcx), %xmm14
    movdqu 240(%rcx), %xmm15
    movq 16(%rcx), %rsp
    jmpq *80(%rcx)
__chkstk:
___chkstk_ms:
_chkstk:
    ret
GetCurrentThreadId:
    movl %gs:0x48, %eax
    ret
GetCurrentProcessId:
    movl $1000, %eax
    ret
GetLastError:
    movl %gs:0x68, %eax
    ret
SetLastError:
RtlSetLastWin32Error:
    movl %ecx, %gs:0x68
    ret
GetCurrentProcess:
    movq $-1, %rax
    ret
GetCurrentThread:
    movq $-2, %rax
    ret
InterlockedPushEntrySList:
    movq 8(%rcx), %rax
    movq %rax, (%rdx)
    movq %rdx, 8(%rcx)
    incw (%rcx)
    ret
InterlockedFlushSList:
    xorl %eax, %eax
    xchgq %rax, 8(%rcx)
    movw $0, (%rcx)
    ret
