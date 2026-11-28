## Подготовка на ВМ контроллере ansible

```sh
sudo apt update
sudo apt install -y ansible git
cd ansible
```

Отредактируйте `inventory` и `group_vars/all.yml` IP-адреса ВМ и URL GitHub-репозитория. Заполните шаблон секретов и зашифруйте

```sh
cp group_vars/vault.yml.example group_vars/vault.yml
nano group_vars/vault.yml
ansible-vault encrypt group_vars/vault.yml
```

Запуск из каталога ansible

```sh
ansible-playbook -i inventory playbook_tg_bot.yml --ask-vault-pass -K
```

Плейбук устанавливает PostgreSQL и создаёт БД/роли/таблицы на ВМ1, создаёт физическую реплику на ВМ2, готовит пользователя SSH для чтения логов, клонирует ветку ansible с GitHub на ВМ3, устанавливает Python-зависимости, генерирует защищённый env-файл и включает systemd-сервис бота

## Проверка

```sh
# Master
su postgres -c "psql -d practice_db -c 'SELECT client_addr, state FROM pg_stat_replication;'"

# Slave
sudo systemctl status postgresql-standby
sudo -u postgres psql -d practice_db -c 'SELECT pg_is_in_recovery();'

# Bot (Debian)
sudo systemctl status telegram-db-bot
sudo journalctl -u telegram-db-bot -n 50 --no-pager
```

Ожидается `state=streaming` на Master и `pg_is_in_recovery=t` на Slave
