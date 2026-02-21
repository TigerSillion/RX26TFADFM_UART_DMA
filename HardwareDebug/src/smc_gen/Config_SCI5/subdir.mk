################################################################################
# Automatically-generated file. Do not edit!
################################################################################

# Add inputs and outputs from these tool invocations to the build variables
C_SRCS += \
../src/smc_gen/Config_SCI5/Config_SCI5.c \
../src/smc_gen/Config_SCI5/Config_SCI5_user.c 

COMPILER_OBJS += \
src/smc_gen/Config_SCI5/Config_SCI5.obj \
src/smc_gen/Config_SCI5/Config_SCI5_user.obj 

C_DEPS += \
src/smc_gen/Config_SCI5/Config_SCI5.d \
src/smc_gen/Config_SCI5/Config_SCI5_user.d 

# Each subdirectory must supply rules for building sources it contributes
src/smc_gen/Config_SCI5/%.obj: ../src/smc_gen/Config_SCI5/%.c 
	@echo 'Scanning and building file: $<'
	ccrx -subcommand="src\smc_gen\Config_SCI5\cDepSubCommand.tmp" -output=dep="$(@:%.obj=%.d)" -MT="$(@:%.d=%.obj)" -MT="$(@:%.obj=%.d)" "$<"
	ccrx -subcommand="src\smc_gen\Config_SCI5\cSubCommand.tmp" "$<"


