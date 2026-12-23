import unittest
from unittest.mock import patch

from sqlalchemy import event
from sqlmodel import SQLModel, create_engine

import database
from models import DownloadTask


class SaveTaskTests(unittest.TestCase):
    def test_save_keeps_task_available_and_does_not_reload_it(self):
        engine = create_engine('sqlite://')
        SQLModel.metadata.create_all(engine)
        statements = []

        def record_statement(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(engine, 'before_cursor_execute', record_statement)
        task = DownloadTask(id='save-test', type='direct', original_link='https://example.test')
        with patch.object(database, 'engine', engine):
            database.save_task(task)
            task.progress = 42
            task.files_json = [{'name': 'file', 'progress': 42}]
            database.save_task(task)
            self.assertEqual(task.progress, 42)
            self.assertEqual(task.files_json[0]['name'], 'file')
            self.assertFalse(any(sql.lstrip().upper().startswith('SELECT') for sql in statements))
            stored = database.get_task(task.id)
            self.assertEqual(stored.progress, 42)
            self.assertEqual(stored.files_json, task.files_json)
        engine.dispose()
