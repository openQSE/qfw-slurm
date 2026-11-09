#define _POSIX_C_SOURCE 200809L

#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#include "qfw_slurm_native.h"
#include "qsgp_internal.h"

/* HRES envelopes use one bounded UTF-8 document inside the QSGP frame. */
#define HRES_LIMIT 32768U

int main(int argc, char **argv)
{
	struct qfw_plugin_config config;
	struct qsgp_builder builder;
	struct qsgp_frame frame = {0};
	struct qsgp_header header;
	struct qsgp_peer_identity peer;
	struct qsgp_cursor cursor;
	struct qsgp_tlv tlv;
	struct timespec deadline;
	struct itimerval watchdog = {0};
	sigset_t alarm_signal;
	uint8_t *credential = NULL, *reply = NULL, *decoded = NULL;
	size_t credential_size = 0, reply_size = 0, decoded_size = 0;
	char error[QFW_PLUGIN_MAX_ERROR + 1U] = {0};
	uint64_t correlation;
	int fd = -1, rc = 1;

	if (argc != 3 || strlen(argv[2]) > HRES_LIMIT) {
		fprintf(stderr, "usage: qfw-slurm-hres CONFIG REQUEST_JSON\n");
		return 2;
	}
	if (qfw_plugin_config_load(argv[1], &config, error,
		sizeof(error))) {
		fprintf(stderr, "%s\n", error);
		return 2;
	}
	if (qsgp_deadline_after_ms(&deadline, config.request_timeout_ms))
		return 1;
	/* Bound local authentication as well as socket I/O. */
	watchdog.it_value.tv_sec = config.request_timeout_ms / 1000U;
	watchdog.it_value.tv_usec = (config.request_timeout_ms % 1000U) * 1000U;
	sigemptyset(&alarm_signal);
	sigaddset(&alarm_signal, SIGALRM);
	if (signal(SIGALRM, SIG_DFL) == SIG_ERR ||
		sigprocmask(SIG_UNBLOCK, &alarm_signal, NULL) ||
		setitimer(ITIMER_REAL, &watchdog, NULL))
		return 1;
	correlation = (uint64_t)deadline.tv_nsec ^
		((uint64_t)getpid() << 32) ^ (uint64_t)deadline.tv_sec;
	if (qsgp_builder_init(&builder, QSGP_HEADER_SIZE))
		return 1;
	if (qsgp_builder_add_string(&builder, QSGP_TLV_HRES_DOCUMENT, argv[2],
		HRES_LIMIT) || qsgp_builder_finish(&builder, QSGP_HRES_REQUEST,
		correlation, &frame)) {
		qsgp_builder_destroy(&builder);
		return 1;
	}
	if (qsgp_munge_encode(frame.data, frame.size, &credential,
		&credential_size))
		goto out;
	fd = qsgp_connect_deadline(config.gateway_host, config.gateway_port,
		&deadline);
	if (fd < 0 || qsgp_send_credential(fd, credential,
		credential_size, &deadline) || qsgp_receive_credential(fd,
		&reply, &reply_size, config.max_credential_bytes, &deadline))
		goto out;
	if (qsgp_munge_decode(reply, reply_size, &decoded, &decoded_size,
		&peer) || peer.uid != config.expected_munge_uid ||
		qsgp_decode_header(decoded, decoded_size, &header) ||
		header.message_type != QSGP_HRES_RESPONSE ||
		header.correlation_id != correlation)
		goto out;
	cursor = (struct qsgp_cursor) {
		.data = decoded + QSGP_HEADER_SIZE,
		.size = decoded_size - QSGP_HEADER_SIZE,
	};
	if (qsgp_cursor_next(&cursor, &tlv) != 1 ||
		tlv.type != QSGP_TLV_HRES_DOCUMENT || tlv.length > HRES_LIMIT ||
		memchr(tlv.value, '\0', tlv.length) ||
		cursor.offset != cursor.size)
		goto out;
	if (fwrite(tlv.value, 1, tlv.length, stdout) != tlv.length)
		goto out;
	rc = 0;
out:
	if (fd >= 0)
		close(fd);
	free(reply);
	qsgp_munge_free(credential);
	qsgp_munge_free(decoded);
	qsgp_frame_destroy(&frame);
	return rc;
}
