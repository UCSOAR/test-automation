# Host simulator: real sts.c + suites + mock drivers.  `make -C target/host`
CC      ?= cc
CFLAGS  ?= -O1 -g -Wall -Wextra -Werror -std=c11 -D_POSIX_C_SOURCE=200809L -Wpedantic
INC      = -I.. -I../suites
SRC      = main.c mock_drivers.c ../sts.c ../sts_tables_weak.c $(wildcard ../suites/*.c) $(EXTRA_SUITES)
OUT     ?= build/sts_host

$(OUT): $(SRC) ../sts.h ../suites/sts_drivers.h
	@mkdir -p build
	$(CC) $(CFLAGS) $(INC) -DSTS_BOARD='"soar-sim"' -o $@ $(SRC) -lm

clean:
	rm -rf build
.PHONY: clean
