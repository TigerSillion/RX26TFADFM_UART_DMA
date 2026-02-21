################################################################################
# Automatically-generated file. Do not edit!
################################################################################

# Add inputs and outputs from these tool invocations to the build variables
C_SRCS += \
../src/app/uart_dma/uart_dma_demo.c \
../src/app/uart_dma/uart_dma_port.c 

COMPILER_OBJS += \
src/app/uart_dma/uart_dma_demo.obj \
src/app/uart_dma/uart_dma_port.obj 

C_DEPS += \
src/app/uart_dma/uart_dma_demo.d \
src/app/uart_dma/uart_dma_port.d 

# Each subdirectory must supply rules for building sources it contributes
src/app/uart_dma/%.obj: ../src/app/uart_dma/%.c 
	@echo 'Scanning and building file: $<'
	ccrx -subcommand="src\app\uart_dma\cDepSubCommand.tmp" -output=dep="$(@:%.obj=%.d)" -MT="$(@:%.d=%.obj)" -MT="$(@:%.obj=%.d)" "$<"
	ccrx -subcommand="src\app\uart_dma\cSubCommand.tmp" "$<"


