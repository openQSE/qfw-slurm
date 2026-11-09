#define _POSIX_C_SOURCE 200809L

#include <munge.h>
#include <unistd.h>

/* Fault injection confined to the helper process through LD_PRELOAD. */
munge_err_t munge_encode(char **credential, munge_ctx_t context,
	const void *payload, int length)
{
	(void)credential;
	(void)context;
	(void)payload;
	(void)length;
	sleep(60);
	return EMUNGE_SUCCESS;
}
