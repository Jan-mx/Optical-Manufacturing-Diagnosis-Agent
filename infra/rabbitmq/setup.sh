#!/bin/sh
set -eu
rabbitmqctl -q import_definitions /etc/rabbitmq/topology.json
rabbitmqctl -q set_permissions -p omda omda_publisher '^$' '^omda\.events$' '^$'
rabbitmqctl -q authenticate_user omda_publisher "$RABBITMQ_DEFAULT_PASS" >/dev/null
for domain in mes qms; do
    user="omda_$domain"
    if [ "$domain" = mes ]; then password=$MES_MQ_PASSWORD; else password=$QMS_MQ_PASSWORD; fi
    if ! rabbitmqctl -q list_users --no-table-headers | cut -f1 | grep -Fxq "$user"; then
        rabbitmqctl -q add_user "$user" "$password" >/dev/null
    fi
    rabbitmqctl -q authenticate_user "$user" "$password" >/dev/null
    rabbitmqctl -q set_permissions -p omda "$user" '^$' '^$' "^omda\\.$domain$"
done
