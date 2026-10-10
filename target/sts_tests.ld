/* Add this inside SECTIONS { ... } of your STM32 linker script
 * (e.g. STM32F4xx_FLASH.ld), next to .rodata. It keeps every STS_TEST()
 * descriptor even with --gc-sections and exports the table bounds. */
  .sts_tests :
  {
    . = ALIGN(4);
    PROVIDE(__start_sts_tests = .);
    KEEP(*(sts_tests))
    PROVIDE(__stop_sts_tests = .);
    . = ALIGN(4);
  } >FLASH
