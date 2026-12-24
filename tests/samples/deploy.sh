#!/usr/bin/env bash
source ./lib.sh

# Builds everything.
build() {
  clean
  make all
}

function clean { rm -rf out; }

build
