# The few machine instructions that AIL cannot say: going into a program and back, switching stacks, faults, slices of time.
# os/make/cpu.py turns this into os/cpu.bin; os/cpu.ail puts it into memory and fills in the first part.
# Programs run in ring 3, the system and the firmware in ring 0. Only one processor is used.
base:
kernel_rsp: .quad 0            # 0    where the stack of the system begins for this task
user_rsp:   .quad 0            # 8
on_call:    .quad 0            # 16   AIL: fn(frame ptr), a program calls the system
on_slice:   .quad 0            # 24   AIL: fn(), its time is over
on_fault:   .quad 0            # 32   AIL: fn(), never returns
on_page:    .quad 0            # 40   AIL: fn(address i64, error i64) i32, 1 if there is memory now
slice_end:  .quad -1           # 48   processor cycle after which others get their turn
tss_stack:  .quad 0            # 56   address of the stack pointer in the task state segment
kernel_cs:  .quad 0            # 64
kernel_ss:  .quad 0            # 72
user_cs:    .quad 0            # 80
user_ss:    .quad 0            # 88
f_vector:   .quad 0            # 96   about the last fault
f_error:    .quad 0            # 104
f_rip:      .quad 0            # 112
f_cs:       .quad 0            # 120
f_rsp:      .quad 0            # 128
f_cr2:      .quad 0            # 136
s_rip:      .quad 0            # 144  where a program was stopped
s_flags:    .quad 0            # 152
s_rsp:      .quad 0            # 160
            .fill 88
            .quad system_call - base    # 256
            .quad enter - base          # 264
            .quad leave - base          # 272
            .quad switch - base         # 280
            .quad resume - base         # 288
            .quad stubs - base          # 296
            .quad irq - base            # 304
            .quad exception - base      # 312
            .quad exception_plain - base # 320
            .quad go_on - base          # 328
            .quad f_all - base          # 336
            .quad usb_came - base       # 344

# --- a program calls: the frame is xmm0-5, r15 r14 r13 r12 rbp rbx r9 r8 r10 rdx rsi rdi rax r11 (flags) rcx (place) rsp ---
system_call:
    movq %rsp, user_rsp(%rip)
    movq kernel_rsp(%rip), %rsp
    pushq user_rsp(%rip)
    pushq %rcx
    pushq %r11
    pushq %rax
    pushq %rdi
    pushq %rsi
    pushq %rdx
    pushq %r10
    pushq %r8
    pushq %r9
    pushq %rbx
    pushq %rbp
    pushq %r12
    pushq %r13
    pushq %r14
    pushq %r15
    subq $96, %rsp
    movaps %xmm0, 0(%rsp)
    movaps %xmm1, 16(%rsp)
    movaps %xmm2, 32(%rsp)
    movaps %xmm3, 48(%rsp)
    movaps %xmm4, 64(%rsp)
    movaps %xmm5, 80(%rsp)
    movq %rsp, %rcx
    subq $32, %rsp
    sti
    call *on_call(%rip)
    cli
    addq $32, %rsp
back:
    movaps 0(%rsp), %xmm0
    movaps 16(%rsp), %xmm1
    movaps 32(%rsp), %xmm2
    movaps 48(%rsp), %xmm3
    movaps 64(%rsp), %xmm4
    movaps 80(%rsp), %xmm5
    addq $96, %rsp
    popq %r15
    popq %r14
    popq %r13
    popq %r12
    popq %rbp
    popq %rbx
    popq %r9
    popq %r8
    popq %r10
    popq %rdx
    popq %rsi
    popq %rdi
    popq %rax
    popq %r11
    popq %rcx
    popq %rsp
    .byte 0x48
    sysret

# resume(frame): go on in a program with these registers. The frame lies on the stack of the system.
resume:
    cli
    movq %rcx, %rsp
    jmp back

# switch(save ptr, rsp i64): go on with another stack.
switch:
    pushq %rbx
    pushq %rbp
    pushq %rsi
    pushq %rdi
    pushq %r12
    pushq %r13
    pushq %r14
    pushq %r15
    subq $520, %rsp
    fxsave64 (%rsp)
    movq %rsp, (%rcx)
    movq %rdx, %rsp
    fxrstor64 (%rsp)
    addq $520, %rsp
    popq %r15
    popq %r14
    popq %r13
    popq %r12
    popq %rdi
    popq %rsi
    popq %rbp
    popq %rbx
    ret

# enter(place i64, rsp i64, registers ptr) i64: call code of a program with rcx rdx r8 r9 rdi rsi; ends with leave(value).
enter:
    pushq %rbx
    pushq %rbp
    pushq %rsi
    pushq %rdi
    pushq %r12
    pushq %r13
    pushq %r14
    pushq %r15
    subq $520, %rsp
    fxsave64 (%rsp)
    cli
    movq tss_stack(%rip), %r10
    pushq kernel_rsp(%rip)
    pushq (%r10)
    movq %rsp, kernel_rsp(%rip)
    movq %rsp, (%r10)
    pushq user_ss(%rip)
    pushq %rdx
    pushq $0x202
    pushq user_cs(%rip)
    pushq %rcx
    movq %r8, %rax
    movq 0(%rax), %rcx
    movq 8(%rax), %rdx
    movq 16(%rax), %r8
    movq 24(%rax), %r9
    movq 32(%rax), %rdi
    movq 40(%rax), %rsi
    xorl %eax, %eax
    xorl %ebx, %ebx
    xorl %ebp, %ebp
    xorl %r10d, %r10d
    xorl %r11d, %r11d
    xorl %r12d, %r12d
    xorl %r13d, %r13d
    xorl %r14d, %r14d
    xorl %r15d, %r15d
    iretq

leave:
    cli
    movq kernel_rsp(%rip), %rsp
    movq tss_stack(%rip), %r10
    popq (%r10)
    popq kernel_rsp(%rip)
    sti
    fxrstor64 (%rsp)
    addq $520, %rsp
    popq %r15
    popq %r14
    popq %r13
    popq %r12
    popq %rdi
    popq %rsi
    popq %rbp
    popq %rbx
    movq %rcx, %rax
    ret

# --- interrupts: the firmware deals with them; if a program was running too long, others get their turn afterwards ---
irq:
    testb $3, 16(%rsp)
    jz 1f
    pushq %rax
    pushq %rdx
    rdtsc
    shlq $32, %rdx
    orq %rdx, %rax
    cmpq slice_end(%rip), %rax
    popq %rdx
    jb 2f
    movq 16(%rsp), %rax
    movq %rax, s_rip(%rip)
    movq 32(%rsp), %rax
    movq %rax, s_flags(%rip)
    movq 40(%rsp), %rax
    movq %rax, s_rsp(%rip)
    leaq preempt(%rip), %rax
    movq %rax, 16(%rsp)
    movq kernel_cs(%rip), %rax
    movq %rax, 24(%rsp)
    movq $2, 32(%rsp)
    movq kernel_rsp(%rip), %rax
    movq %rax, 40(%rsp)
    movq kernel_ss(%rip), %rax
    movq %rax, 48(%rsp)
    movq $-1, slice_end(%rip)
2:  popq %rax
1:  xchgq %rax, (%rsp)
    movq (%rax), %rax
    xchgq %rax, (%rsp)
    ret

preempt:
    pushq user_ss(%rip)
    pushq s_rsp(%rip)
    pushq s_flags(%rip)
    pushq user_cs(%rip)
    pushq s_rip(%rip)
    pushq %rax
    pushq %rbx
    pushq %rcx
    pushq %rdx
    pushq %rsi
    pushq %rdi
    pushq %rbp
    pushq %r8
    pushq %r9
    pushq %r10
    pushq %r11
    pushq %r12
    pushq %r13
    pushq %r14
    pushq %r15
    subq $512, %rsp
    fxsave64 (%rsp)
    subq $32, %rsp
    cld
    sti
    call *on_slice(%rip)
    cli
    addq $32, %rsp
all_back:
    fxrstor64 (%rsp)
    addq $512, %rsp
    popq %r15
    popq %r14
    popq %r13
    popq %r12
    popq %r11
    popq %r10
    popq %r9
    popq %r8
    popq %rbp
    popq %rdi
    popq %rsi
    popq %rdx
    popq %rcx
    popq %rbx
    popq %rax
    iretq

# go_on(all ptr): go on in a program with all registers, as they were pushed above, from the numbers (fxsave) to its ss.
go_on:
    cli
    movq %rcx, %rsp
    jmp all_back

# usb_came(data ptr, length i64, box ptr, status i32) i64: the firmware brings what a USB mouse sent, at any moment, on any stack.
# The box: how many came, the last trouble, how many troubles, 0; then 256 places of 72 bytes: the length, 0, the data. See mice.ail.
usb_came:
    pushq %rsi
    pushq %rdi
    testl %r9d, %r9d
    jnz 5f
    testq %rcx, %rcx
    jz 6f
    movl (%r8), %eax
    andl $255, %eax
    imull $72, %eax, %eax
    leaq 16(%r8,%rax), %rdi
    cmpl $64, %edx
    jbe 4f
    movl $64, %edx
4:  movl %edx, (%rdi)
    addq $8, %rdi
    movq %rcx, %rsi
    movl %edx, %ecx
    cld
    rep movsb
    incl (%r8)
    jmp 6f
5:  movl %r9d, 4(%r8)
    incl 8(%r8)
6:  popq %rdi
    popq %rsi
    xorl %eax, %eax
    ret

# --- faults ---
exception_plain:               # those without an error number get one
    pushq (%rsp)
    movq $0, 8(%rsp)
exception:
    pushq %rax
    pushq %rcx
    pushq %rdx
    movq 24(%rsp), %rax
    movzbl 8(%rax), %eax
    cmpl $14, %eax
    jne 3f
    pushq %r8
    pushq %r9
    pushq %r10
    pushq %r11
    pushq %rbp
    movq %rsp, %rbp
    subq $128, %rsp
    andq $-16, %rsp
    movaps %xmm0, 32(%rsp)
    movaps %xmm1, 48(%rsp)
    movaps %xmm2, 64(%rsp)
    movaps %xmm3, 80(%rsp)
    movaps %xmm4, 96(%rsp)
    movaps %xmm5, 112(%rsp)
    movq %cr2, %rcx
    movq 72(%rbp), %rdx
    cld
    call *on_page(%rip)
    movaps 32(%rsp), %xmm0
    movaps 48(%rsp), %xmm1
    movaps 64(%rsp), %xmm2
    movaps 80(%rsp), %xmm3
    movaps 96(%rsp), %xmm4
    movaps 112(%rsp), %xmm5
    movq %rbp, %rsp
    popq %rbp
    popq %r11
    popq %r10
    popq %r9
    popq %r8
    testl %eax, %eax
    movl $14, %eax
    jz 3f
    popq %rdx
    popq %rcx
    popq %rax
    addq $16, %rsp
    iretq
3:  movq %rax, f_vector(%rip)
    fxsave64 f_all(%rip)
    movq %r15, f_all+512(%rip)
    movq %r14, f_all+520(%rip)
    movq %r13, f_all+528(%rip)
    movq %r12, f_all+536(%rip)
    movq %r11, f_all+544(%rip)
    movq %r10, f_all+552(%rip)
    movq %r9, f_all+560(%rip)
    movq %r8, f_all+568(%rip)
    movq %rbp, f_all+576(%rip)
    movq %rdi, f_all+584(%rip)
    movq %rsi, f_all+592(%rip)
    movq (%rsp), %rax
    movq %rax, f_all+600(%rip)     # rdx
    movq 8(%rsp), %rax
    movq %rax, f_all+608(%rip)     # rcx
    movq %rbx, f_all+616(%rip)
    movq 16(%rsp), %rax
    movq %rax, f_all+624(%rip)     # rax
    movq 40(%rsp), %rax
    movq %rax, f_all+632(%rip)     # place, segment, flags, stack, segment
    movq 48(%rsp), %rax
    movq %rax, f_all+640(%rip)
    movq 56(%rsp), %rax
    movq %rax, f_all+648(%rip)
    movq 64(%rsp), %rax
    movq %rax, f_all+656(%rip)
    movq 72(%rsp), %rax
    movq %rax, f_all+664(%rip)
    movq 32(%rsp), %rax
    movq %rax, f_error(%rip)
    movq 40(%rsp), %rax
    movq %rax, f_rip(%rip)
    movq 48(%rsp), %rax
    movq %rax, f_cs(%rip)
    movq 64(%rsp), %rax
    movq %rax, f_rsp(%rip)
    movq %cr2, %rax
    movq %rax, f_cr2(%rip)
    testb $3, 48(%rsp)
    jz 4f
    movq kernel_rsp(%rip), %rsp
4:  andq $-16, %rsp
    subq $32, %rsp
    cld
    sti
    call *on_fault(%rip)
5:  hlt
    jmp 5b

    .balign 16
f_all:                         # all registers at the last fault, in the order of preempt
    .fill 672

    .balign 16
stubs:                         # 256 times: CALL one of the above; what the firmware would do, 8 bytes; the number
    .fill 4096, 1, 0xCC
