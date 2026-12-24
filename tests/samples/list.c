#include "list.h"
#include <stdio.h>

struct node { int value; struct node *next; };

/* Adds a value. */
static struct node *push(struct node *head, int value) {
    return make(value, head);
}

int size(struct node *head) { return head ? 1 + size(head->next) : 0; }
