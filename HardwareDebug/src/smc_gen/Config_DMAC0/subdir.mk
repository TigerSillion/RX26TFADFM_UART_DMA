################################################################################
# Automatically-generated file. Do not edit!
################################################################################

# Add inputs and outputs from these tool invocations to the build variables
C_SRCS += \
../src/smc_gen/Config_DMAC0/Config_DMAC0.c \
../src/smc_gen/Config_DMAC0/Config_DMAC0_user.c 

COMPILER_OBJS += \
src/smc_gen/Config_DMAC0/Config_DMAC0.obj \
src/smc_gen/Config_DMAC0/Config_DMAC0_user.obj 

C_DEPS += \
src/smc_gen/Config_DMAC0/Config_DMAC0.d \
src/smc_gen/Config_DMAC0/Config_DMAC0_user.d 

# Each subdirectory must supply rules for building sources it contributes
src/smc_gen/Config_DMAC0/%.obj: ../src/smc_gen/Config_DMAC0/%.c 
	@echo 'Scanning and building file: $<'
	ccrx -subcommand="src\smc_gen\Config_DMAC0\cDepSubCommand.tmp" -output=dep="$(@:%.obj=%.d)" -MT="$(@:%.d=%.obj)" -MT="$(@:%.obj=%.d)" "$<"
	ccrx -subcommand="src\smc_gen\Config_DMAC0\cSubCommand.tmp" "$<"


